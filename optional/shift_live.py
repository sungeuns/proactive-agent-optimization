"""Measure local automatic schedule updates and a resumed customer process."""

import hashlib
import json
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path

from tools import shift
from tools import shift_kit as kit
from tools.cutoff_screen import Owner
from tools.sale_times import require

from . import agenda_live as lab
from . import shift_store

a, t, c, now, wait = lab.agent, lab.t, lab.c, lab.now, lab.wait
MODES = ("html", "regular", "fixed", "one", "latest", "resume", "signal")
# Starting schedule at registration, second 2 and second 4. Repeating a value means no edit.
CASES = {
    "posted": (None, 13, 13),
    "reposted": (None, 6, 13),
    "steady": (6, 6, 6),
    "delay": (6, 13, 13),
    "twice": (6, 9, 13),
    "early": (19, 17, 6),
    "restore": (6, 17, 6),
    "relist": (6, None, 13),
    "cancel": (6, None, None),
    "above": (6, 13, 6),
    "slow": (None, 6, 13),
    "offline": (None, 6, 13),
}
RAW = kit.ROOT / "results/measured"
CADENCE = 14
LENGTH = 10


def run(
    case, folder, call, change, read, pair, public, private, html, shop, pool, screens
):
    events = CASES[case]
    price = 97501 if case == "above" else 97500
    epoch = (now() // 1000 + 4) * 1000

    def at(sec):
        return epoch + sec * 1000

    def timed(fn, *args, **kwargs):
        before = now()
        value = fn(*args, **kwargs)
        return {"before": before, "result": value, "completed": now()}

    def snapshot():
        f = shop / "11.json"
        return json.loads(f.read_bytes()) if f.is_file() else None

    def save(sec):
        result = (
            timed(change, at(sec) // 1000, at(sec + LENGTH) // 1000, unit=price)
            if sec
            else timed(change)
        )
        result["packet"] = snapshot()
        # Independent read for scoring only, never passed into a watcher.
        result["pair"] = pair()
        result["sampled"] = now()
        return result

    offset = list(CASES).index(case) % len(MODES)
    modes = MODES[offset:] + MODES[:offset]
    lanes = {name: {"checks": []} for name in modes}
    rec = {"epoch": epoch, "lanes": lanes, "edits": [save(events[0])]}
    rec["initial"] = call("cart:11")
    doc = read(True)
    rec["preview"] = {
        "html": read()["html"],
        "prices": doc["prices"],
        "hint": (doc["extensions"] or {}).get(a.FIELD),
    }
    owners = {}
    for m, screen in zip(modes, screens, strict=True):
        lane = lanes[m]

        def send(alert, duration, lane=lane, screen=screen):
            require(alert["sku"] == "LEAD-B" and alert["total"] == 100000)
            lane["sent"] = now()
            return screen.send("clock_exact", timeout=duration)

        def close(ident, lane=lane, screen=screen):
            screen.close(ident)
            lane["closed"] = now()

        owners[m] = Owner(send, close)
    marks = [[] for m in modes]
    activated = threading.Event()
    stop = threading.Event()

    def observe():
        wall, mono = now(), t.lab.x.ms()
        while not stop.is_set():
            t.lab.observe(screens, marks, epoch)
            time.sleep(0.017)
        t.lab.check_drift(wall, mono)

    def timer():
        while not stop.is_set():
            for owner in owners.values():
                owner.poll()
            time.sleep(0.009)

    def watch(m):
        lane = lanes[m]
        home = folder / (case + m)
        grant = lab.policy(epoch, m) | {"reads": 2, "cadence": CADENCE}

        def invoke(*args, packet=None):
            return json.loads(
                subprocess.check_output(
                    [sys.executable, "-I", "-B", kit.ZIP, *args],
                    input=c.compact(packet),
                    timeout=33,
                )
            )

        def ordinary(fetch, p):
            if m == "html":
                raw, _ = fetch("/html/11", html=True)
                return lab.price_block(raw.decode())
            return shift.launch.product(fetch, p)

        wait(epoch)
        if m in ("regular", "html", "signal"):
            lane["begin"] = a.begin(home, grant)
            for i in (0, 1):
                if i:
                    if m == "signal":
                        if not activated.wait(32):
                            raise ValueError("Missing activation decision")
                        if not rec.get("start", {}).get("result", {}).get("updates"):
                            break
                        if case == "slow":
                            wait(at(events[-1] + LENGTH) + 1300)
                        lane["arrived"] = now()
                    else:
                        wait(lane["checks"][0]["next"])

                def plan(p, stamp, used, hint):
                    return (
                        stamp + 1000
                        if m == "signal" and used == 1
                        else a.plan(p, stamp, used, None)
                    )

                paths = iter([html if m == "html" else public, private])
                value = a.tick(
                    home,
                    lambda origin, paths=paths: c.HTTPS(origin, next(paths)),
                    reader=ordinary,
                    planner=plan,
                )
                lane["checks"].append(value)
        else:
            limit = {"fixed": 0, "one": 1, "latest": 4, "resume": 4}[m]
            lane["begin"] = invoke(
                "begin",
                home,
                "--shop",
                shop,
                "--guest-cart",
                "--recheck",
                "--moves",
                str(limit),
                packet=grant,
            )
            lane["processes"] = []
            network = ["--lab", *map(str, public + private)]

            def collect(operation):
                obj = timed(invoke, operation, home, *network)
                extra = obj.pop("result")
                lane["checks"].extend(extra.pop("checks"))
                lane["processes"].append(obj | extra)

            if m == "resume":
                collect("tick")
                wait(
                    at(events[-1] + LENGTH) + 1400 if case == "offline" else at(5) + 250
                )
            collect("run")
        final = lane["checks"][-1]
        lane["accepted"] = owners[m].deliver(final)

    require(now() < epoch)
    sampler = pool.submit(observe)
    timers = pool.submit(timer)
    tasks = [pool.submit(watch, m) for m in modes]
    try:
        for i in (1, 2):
            if events[i] != events[i - 1]:
                wait(at(2 * i))
                rec["edits"].append(save(events[i]))
        if events[-1]:
            start = events[-1]
            wait(at(start) + 70)
            rec["start"] = timed(change, job="start")
            activated.set()
            rec["active"] = timed(call, "cart:11")
            wait(at(start + LENGTH - 2))
            rec["last"] = timed(call, "cart:11")
            wait(at(start + LENGTH) + 100)
            rec["end"] = timed(change, job="end")
            wait(at(start + LENGTH + 1) + 100)
        else:
            activated.set()
            wait(at(11))
        rec["after"] = timed(call, "cart:11")
        rec["final_packet"] = snapshot()
        for task in tasks:
            task.result(timeout=30)
        rec["finish"] = now()
        wait(now() + 350)
    finally:
        stop.set()
        activated.set()
        sampler.result(timeout=5)
        timers.result(timeout=5)
        for owner in owners.values():
            owner.stop()
    for m, series in zip(modes, marks, strict=True):
        lanes[m]["frames"] = t.lab.encode(series)
    return rec


def measure(cases):
    require(
        kit.ZIP.read_bytes() == kit.package() and cases and set(cases) <= set(CASES)
    )
    x = t.lab.x
    x.PANEL["clock_exact"] = ("OfferWatch  /  LEAD-B", "배송비 포함  100,000원")
    x.PANEL["clock_wrong"] = ("OfferWatch  /  LEAD-B", "배송비 포함  100,001원")
    with ExitStack() as stack:
        folder = Path(stack.enter_context(tempfile.TemporaryDirectory(dir="/tmp")))
        shop = folder / "shop"
        shop.mkdir(mode=0o700)
        cart = folder / "cart.php"
        with zipfile.ZipFile(kit.ZIP) as archive:
            cart.write_bytes(archive.read(kit.base.PLUGIN))
            plugin = folder / "shift.php"
            plugin.write_bytes(archive.read(kit.PLUGIN))
        call, change, read, pair = stack.enter_context(
            shift_store.store(plugin, cart, shop)
        )
        change()
        port, ca = stack.enter_context(lab.agenda_store.live.guard.server(folder, call))
        public = stack.enter_context(lab.next_bridge.server(folder / "public", read))
        html = stack.enter_context(lab.markup(folder / "html", read))
        pool = stack.enter_context(ThreadPoolExecutor(12))
        screens = [stack.enter_context(x.desktop()) for _ in MODES]
        list(pool.map(lambda s: s.calibrate(prefix="clock_"), screens))
        for case in cases:
            row = run(
                case,
                folder,
                call,
                change,
                read,
                pair,
                public.lab,
                (int(port), ca),
                html,
                shop,
                pool,
                screens,
            )
            row.update(
                kit=hashlib.sha256(kit.package()).hexdigest(),
                calibration=[{v: k for k, v in s.templates.items()} for s in screens],
            )
            print(
                case,
                {
                    m: [v["state"] for v in lane["checks"]]
                    for m, lane in row["lanes"].items()
                },
                flush=True,
            )
            (RAW / ("shift-release-" + case + ".json")).write_bytes(c.compact(row) + b"\n")


if __name__ == "__main__":
    measure(sys.argv[1:])
