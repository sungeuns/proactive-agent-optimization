"""Compare preferred-time watches through a real isolated WooCommerce webhook and carts."""

import argparse
import json
import secrets
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path

from tools import evening as e
from tools import evening_kit as kit
from tools.cutoff_screen import Owner
from tools.sale_times import require

from . import evening_store
from . import retime_live as relay

t, c, wait, now = relay.t, relay.c, relay.wait, relay.now
RAW = kit.ROOT / "artifacts/evening-latest.json"
REPORT = kit.ROOT / "results/evening-live.json"
MODES = ("html", "early", "first", "adapt", "rescue", "quiet")
UPDATES = ("adapt", "rescue", "quiet")
# First end, current end, whether the deadline change was delivered to the devices.
CASES = {
    "long": (24, 24, False),
    "short": (17, 17, False),
    "cut": (24, 17, True),
    "extend": (17, 24, True),
    "lost_cut": (24, 17, False),
    "lost_extend": (17, 24, False),
    "replace": (24, 24, True),
    "cancel": (24, None, False),
    "cap": (24, 24, False),
}


READERS = ("bare", "time", "api")
REFRESH_RAW = kit.ROOT / "artifacts/evening-refresh-latest.json"
REFRESH_REPORT = kit.ROOT / "results/evening-refresh.json"
EXTRA = {k: CASES[k] for k in ("long", "short", "lost_cut", "lost_extend")}
EXTRA["late"] = (24, 17, False)
EXTRA.update({k: CASES[k] for k in ("replace", "cancel", "cap")})


def grant(epoch, case, m):
    base = epoch // 1000
    return {
        "origin": c.LAB,
        "item": [11, "LEAD-B", 99999 if case == "cap" else 100000],
        "shipping": 2500,
        "prefer": base + (7 if m == "early" else 14),
        "earliest": base + 7,
        "lead": 8,
        "until": base + 27,
    }


def invoke(m, home, action, key, lab, payload):
    flags = []
    if action in ("begin", "receive"):
        flags += ["--store-key", key]
    if action == "begin":
        flags.append("--guest-cart")
        if m in ("first", "adapt", "rescue", *READERS):
            flags.append("--allow-early")
        if m == "rescue":
            flags.append("--extension-retry")
    elif action == "refresh":
        flags += ["--public-once", "--lab", *map(str, lab)]
        flags += {"time": ["--html"], "bare": ["--mask"], "api": []}[m]
    elif action == "tick":
        flags += ["--lab", *map(str, lab)]
    return json.loads(
        subprocess.check_output(
            [
                sys.executable,
                "-I",
                "-B",
                kit.ZIP if m in READERS else kit.CORE,
                action,
                home,
                *flags,
            ],
            input=c.compact(payload),
            timeout=12,
        )
    )


def trial(case, order, folder, key, shop, post, private, html, pool, screens):
    call, change, deliver, _ = shop
    public = order[0] in READERS
    initial, final, forward = (EXTRA if public else CASES)[case]
    edit = 10 if case == "late" else 5
    epoch = (now() // 1000 + 3) * 1000

    def at(sec):
        return epoch + sec * 1000

    def timed(fn, *args):
        before = now()
        result = fn(*args)
        return {"before": before, "completed": now(), "result": result}

    def truth():
        return timed(call, "cart:11")

    def schedule(start, end):
        return timed(change, at(start) // 1000, at(end) // 1000)

    def emit():
        start = now()
        out = deliver()
        done = now()
        require(out["queued"] == 1)
        (packet,) = out["packets"]
        info, wire = post(packet)
        return {"before": start, "drained": done, "completed": now(), **info}, wire

    lanes = {m: {"checks": []} for m in order}
    record = {"epoch": epoch, "initial": truth(), "lanes": lanes}
    owners = {}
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

    marks = [[] for _ in order]
    stop, opened, settled = threading.Event(), threading.Event(), threading.Event()

    def observe():
        wall, mono = now(), t.lab.x.ms()
        while not stop.is_set():
            t.lab.observe(screens, marks, epoch)
            time.sleep(0.018)
        t.lab.check_drift(wall, mono)

    def timer():
        while not stop.is_set():
            for owner in owners.values():
                owner.poll()
            time.sleep(0.01)

    def watch(m):
        lane, home = lanes[m], folder / (case + m)

        def request(action, packet=None):
            return invoke(
                m, home, action, key, html if action == "refresh" else private, packet
            )

        p = grant(epoch, case, m)
        require(now() < epoch)
        wait(epoch)
        lane["begin"] = timed(request, "begin", p)
        require(opened.wait(10))
        lane["open"] = timed(request, "receive", wire)
        due = lane["open"]["result"]["next"]
        if m in UPDATES and forward:
            require(settled.wait(10))
            lane["adjust"] = timed(request, "receive", revision)
            due = lane["adjust"]["result"]["next"]
        if public:
            wait(at(7))
            lane["refresh"] = timed(request, "refresh")
            due = lane["refresh"]["result"]["next"]
        while due is not None:
            wait(due)
            if m in ("html", "early"):
                source = c.HTTPS(c.LAB, html)
                body, _ = source("/html/11", html=True)
                page = relay.old.price_block(body.decode())
                lane["markup"] = {"traffic": source.traffic, "page": page}
                if not page["sale"] or page["unit"] + p["shipping"] > p["item"][2]:
                    break
            decision = request("tick")
            lane["checks"].append(decision)
            require(owners[m].deliver(decision) == bool(decision["alerts"]))
            due = decision["next"]
            require(len(lane["checks"]) <= 2)

    sampler = pool.submit(observe)
    timer_job = pool.submit(timer)
    tasks = [pool.submit(watch, m) for m in order]
    try:
        wait(at(2) + 50)
        record["first"] = schedule(2, initial)
        record["notice"], wire = emit()
        opened.set()
        record["active"] = truth()
        if case in ("cancel", "replace") or initial != final:
            wait(at(edit))
            if case in ("cancel", "replace"):
                record["clear"] = timed(change)
            if final:
                record["edit"] = schedule(5 if case == "replace" else 2, final)
                record["change"], revision = emit()
            else:
                require(deliver()["queued"] == 0)
            settled.set()
        wait(at(edit + 1))
        record["current"] = truth()
        wait(at((final or 17) - 2))
        record["last"] = truth()
        wait(at(final or 17) + 1300)
        record["after"] = truth()
        for task in tasks:
            task.result(timeout=12)
        record["finish"] = now()
        wait(now() + 350)
    finally:
        stop.set()
        sampler.result(timeout=3)
        timer_job.result(timeout=3)
        for owner in owners.values():
            owner.stop()
    for m, series in zip(order, marks, strict=True):
        lanes[m]["frames"] = t.lab.encode(series)
    return record


def measure(*, refresh=False):
    program, build, cases, modes, dest = (
        (kit.ZIP, kit.package, EXTRA, READERS, REFRESH_RAW)
        if refresh
        else (kit.CORE, kit.core, CASES, MODES, RAW)
    )
    require(program.read_bytes() == build())
    x = t.lab.x
    x.PANEL["clock_exact"] = ("OfferWatch  /  LEAD-B", "배송비 포함  100,000원")
    x.PANEL["clock_wrong"] = ("OfferWatch  /  LEAD-B", "배송비 포함  100,001원")
    with ExitStack() as stack:
        folder = Path(stack.enter_context(tempfile.TemporaryDirectory(dir="/tmp")))
        secret = secrets.token_hex(32)
        key = folder / "shop.json"
        key.touch(mode=0o600)
        key.write_bytes(c.compact({"origin": c.LAB, "secret": secret}))
        shop = stack.enter_context(evening_store.store(secret, publish=refresh))
        call, change, deliver, read = shop
        post = stack.enter_context(
            relay.bridge(folder / "relay", key, verify=e.verify, endpoint="/evening")
        )
        port, ca = stack.enter_context(
            evening_store.cutoff_store.guard.server(folder, call)
        )
        if refresh:
            html = stack.enter_context(
                relay.old.next_bridge.server(folder / "public", read)
            ).lab
        else:
            html = stack.enter_context(relay.old.markup(folder / "html", read))
        pool = stack.enter_context(ThreadPoolExecutor(12))
        screens = [stack.enter_context(x.desktop()) for _ in modes]
        list(pool.map(lambda s: s.calibrate(prefix="clock_"), screens))
        data = {
            "kit": t.b.base.digest(build()),
            "cases": {},
            "calibration": [{v: k for k, v in s.templates.items()} for s in screens],
        }
        for i, case in enumerate(cases):
            change()
            require(not deliver()["queued"])
            pos = i % len(modes)
            record = trial(
                case,
                modes[pos:] + modes[:pos],
                folder,
                key,
                shop,
                post,
                (int(port), ca),
                html,
                pool,
                screens,
            )
            print(
                case,
                {
                    m: [r["state"] for r in lane["checks"]]
                    for m, lane in record["lanes"].items()
                },
                flush=True,
            )
            data["cases"][case] = record
            raw = c.compact(data)
            require(secret.encode() not in raw and b'"signature"' not in raw)
            dest.write_bytes(raw + b"\n")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--refresh", action="store_true")
    measure(refresh=cli.parse_args().refresh)
