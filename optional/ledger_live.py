"""Test the first-sale ZIP on a real local WooCommerce shop after an offline interval."""

import json
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path

from tools import ledger_kit as kit
from tools import ledger_sale as watch
from tools.cutoff_screen import Owner
from tools.sale_times import require

from . import ledger_store, next_bridge

t = next_bridge.t
c, n, now = t.c, t.n, t.now
RAW = kit.ROOT / "artifacts/ledger-latest.json"
REPORT = kit.ROOT / "results/ledger-live.json"
CASES = {
    "first": [],
    "missed": [[97500]],
    "above": [[97501]],
    "edited": [[98500, 97500, 98500]],
    "twice": [[97500], [98500]],
}
MODES = ("html", "latest", "one", "episode", "price", "below", "stop")


def invoke(mode, home, action, packet, network):
    if mode in ("latest", "one"):
        return t.invoke(home, action, packet, network)
    flags = {
        "begin": [
            "--guest-cart",
            "--first",
            "episode" if mode == "episode" else "price",
        ],
        "stop": [],
        "hear": ["--lab", str(network[0]), str(network[1])],
    }
    return json.loads(
        subprocess.check_output(
            [sys.executable, "-I", "-B", kit.ZIP, action, home, *flags[action]],
            input=c.compact(packet),
            timeout=10,
        )
    )


def measure():
    for package in (kit, t.kit):
        require(package.ZIP.read_bytes() == package.package())
    x = t.lab.x
    x.PANEL["clock_exact"] = ("OfferWatch  /  LEAD-B", "배송비 포함  100,000원")
    x.PANEL["clock_wrong"] = ("OfferWatch  /  LEAD-B", "배송비 포함  100,001원")
    with ExitStack() as stack:
        folder = Path(stack.enter_context(tempfile.TemporaryDirectory(dir="/tmp")))
        call, change, read = stack.enter_context(ledger_store.store())
        change()
        port, ca = stack.enter_context(t.next_store.live.guard.server(folder, call))
        public = stack.enter_context(next_bridge.server(folder / "public", read))
        pool = stack.enter_context(ThreadPoolExecutor(12))
        screens = [stack.enter_context(x.desktop()) for _ in MODES]
        list(pool.map(lambda s: s.calibrate(prefix="clock_"), screens))
        data = {
            "kits": [t.b.base.digest(package.package()) for package in (kit, t.kit)],
            "calibration": [{v: k for k, v in s.templates.items()} for s in screens],
            "cases": {},
        }
        for i, (case, hidden) in enumerate(CASES.items()):
            data["cases"][case] = trial(
                folder,
                case,
                MODES[i:] + MODES[:i],
                hidden,
                call,
                change,
                read,
                (int(port), ca),
                public,
                pool,
                screens,
            )
            print(
                case,
                {
                    k: v["check"]["state"]
                    for k, v in data["cases"][case]["lanes"].items()
                },
                flush=True,
            )
        # A hidden edit must sever coverage and never appear in a later public summary.
        stamp = now() // 1000
        change(stamp, stamp + 90, 99000, visibility="hidden")
        change(visibility="visible")
        change(stamp, stamp + 90)
        data["restart"] = read(True)["extensions"]
        change()
        data["public"] = public.traffic
        return data


def trial(
    folder, case, order, hidden, call, change, read, network, public, pool, screens
):
    lanes = {m: {} for m in order}
    homes = {m: folder / (case + m) for m in order}
    owners = {}
    rows = []
    rec = {"lanes": lanes, "log": rows}
    start = now() // 1000 - 2
    end = start + 100

    def write(unit=None):
        row = {"before": now()}
        if unit:
            change(start, end, unit)
        else:
            change()
        row["saved"] = now()
        row["cart"] = call("cart:11")
        page = read()
        row["plain"] = n.DATA.sub("", page["html"])
        row["data"] = page["data"]
        row["dates"] = [page["from"], page["until"]]
        row["measured"] = now()
        rows.append(row)
        return page

    initial = write(97500)
    t.wait(rows[0]["saved"] + 2300)

    def register(m):
        if m == "html":
            lanes[m]["created"] = now()
        else:
            reply = invoke(
                m,
                homes[m],
                "begin",
                t.grant("below" if m == "below" else "one", now()),
                network,
            )
            lanes[m]["created"] = reply["created"]
            if m == "stop":
                lanes[m]["check"] = invoke(m, homes[m], "stop", {}, network)

    list(pool.map(register, order))
    write()
    t.wait(max(lane["created"] for lane in lanes.values()) + 2200)
    for episode in hidden:
        for unit in episode:
            write(unit)
        write()
    visible = write(97500)
    msg = rec["packet"] = watch.sample(c.LAB, 11, "LEAD-B", lambda _: public)
    require(msg)
    epoch = rec["epoch"] = now() + 350
    seen = {key: msg[key] for key in ("offer", "origin")}
    for m, screen in zip(order, screens, strict=True):
        lane = lanes[m]

        def send(alert, duration, lane=lane, screen=screen):
            require(alert["total"] == 100000 and alert["sku"] == "LEAD-B")
            lane["sent"] = now()
            return screen.send("clock_exact", timeout=duration)

        def close(ident, lane=lane, screen=screen):
            screen.close(ident)
            lane["closed"] = now()

        owners[m] = Owner(send, close)

    runs = [[] for m in order]
    stop = threading.Event()

    def observe():
        wall, mono = now(), t.lab.x.ms()
        while not stop.is_set():
            t.lab.observe(screens, runs, epoch)
            time.sleep(0.014)
        t.lab.check_drift(wall, mono)

    def timer():
        while not stop.is_set():
            for a in owners.values():
                a.poll()
            time.sleep(0.01)

    def deliver(m):
        lane = lanes[m]
        if m == "stop":
            try:
                invoke(m, homes[m], "hear", msg, network)
            except subprocess.CalledProcessError as e:
                require(e.returncode == 2 and e.output == b"")
                lane["refused"] = True
                return
            raise ValueError("Expected revoked watch")
        if m == "html":
            # Both observed prices are sales. No regular period was delivered.
            require(t.plain(initial) == t.plain(visible) == (True, 97500))
            lane["check"] = {"state": "unseen", "traffic": [], "alerts": []}
            return
        if m == "one":
            rows = msg["history"]["closed"][-1:]
            if rows and rows[0][0] * 1000 > lane["created"] and rows[0][1] <= 97500:
                lane["check"] = {"state": "missed", "traffic": [], "alerts": []}
                return
        packet = seen if m in ("latest", "one") else msg
        lane["check"] = invoke(m, homes[m], "hear", packet, network)
        require(owners[m].deliver(lane["check"]) == bool(lane["check"]["alerts"]))
        lane["repeat"] = invoke(m, homes[m], "hear", packet, network)
        require(not owners[m].deliver(lane["repeat"]))

    def cancel(m):
        reply = invoke(m, homes[m], "hear", rec["void"], network)
        lanes[m]["cancel"] = reply
        owners[m].deliver(reply)

    observer, clock = pool.submit(observe), pool.submit(timer)
    try:
        t.wait(epoch)
        list(pool.map(deliver, order))
        t.wait(now() + 3450)
        rec["closing"] = now()
        change()
        rec["saved"] = now()
        rec["void"] = {
            "origin": c.LAB,
            "product": 11,
            "read": rec["saved"] // 1000,
            "cancel": msg["offer"]["instance"],
        }
        list(pool.map(cancel, [m for m in order if "sent" in lanes[m]]))
        rec["regular"] = call("cart:11")
        require(watch.sample(c.LAB, 11, "LEAD-B", lambda _: public) is None)
        rec["finished"] = now()
        t.wait(now() + 250)
    finally:
        stop.set()
        observer.result(timeout=3)
        clock.result(timeout=3)
        for owner in owners.values():
            owner.stop()
    for m, f in zip(order, runs, strict=True):
        lanes[m]["frames"] = t.lab.encode(f)
    return rec


if __name__ == "__main__":
    RAW.write_text(
        json.dumps(measure(), ensure_ascii=False, separators=(",", ":")) + "\n"
    )
    print(RAW)
