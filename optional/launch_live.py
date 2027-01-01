"""Replay actual paired Google for WooCommerce and saved local Woo schedules."""

import hashlib
import json
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path

from tools import launch_kit as kit
from tools.cutoff_screen import Owner
from tools.sale_times import require

from . import agenda_live as lab
from . import launch_store

a, t, c, now, wait = lab.agent, lab.t, lab.c, lab.now, lab.wait
CONTROL = ("html", "sentence", "regular", "grouped", "same")
MODES = ("regular", "same", "grouped", "revised_html", "revised_json")
# initial sale, final sale, actual start job, cadence
CASES = {
    "short": ((4, 12), (4, 12), 4, 14),
    "early": ((14, 22), (5, 13), 5, 15),
    "lost": ((4, 12), (11, 19), 11, 13),
    "delay": ((4, 12), (11, 19), 11, 13),
    "cancel": ((4, 12), None, None, 8),
    "above": ((4, 12), (4, 12), 4, 8),
}
ROOT = kit.ROOT
RAW = ROOT / "results/measured"
EXPORT = """
const L=require("./tools/launch.js"),d=JSON.parse(require('fs').readFileSync(0,'utf8'));
const report=L.audit({source:JSON.stringify({products:d.products}),saved:JSON.stringify(d.admin),
  origin:"https://offerwatch.invalid",label:"KR",language:"en",now:L.time(d.at)});
if(!report.approved.length)throw new Error(JSON.stringify(report.reasons));
process.stdout.write(JSON.stringify(L.exportRows(report,true)));
"""


def make(pair):
    return json.loads(
        subprocess.check_output(
            ["node", "-e", EXPORT], input=c.compact(pair), cwd=ROOT, timeout=10
        )
    )


def run(case, folder, call, change, read, pair, public, private, pool, screens):
    planned, actual, worker, cadence = CASES[case]
    price = 97501 if case == "above" else 97500
    epoch = (now() // 1000 + 4) * 1000

    def at(second):
        return epoch + second * 1000

    def timed(fn, *args, **kwargs):
        before = now()
        value = fn(*args, **kwargs)
        return {"before": before, "result": value, "completed": now()}

    def schedule(span):
        return (
            timed(change, *(at(v) // 1000 for v in span), unit=price)
            if span
            else timed(change)
        )

    offset = list(CASES).index(case) % len(MODES)
    modes = MODES[offset:] + MODES[:offset]
    lanes = {name: {"checks": []} for name in modes}
    rec = {"epoch": epoch, "first": schedule(planned), "lanes": lanes}
    rec["pair"] = pair()
    files = rec["files"] = make(rec["pair"])
    for ext, body in files.items():
        (folder / ("starts." + ext)).write_text(body)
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
    correction = threading.Event()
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
        grant = lab.policy(epoch, m) | {"reads": 2, "cadence": cadence}
        kind = {
            "revised_html": "html",
            "revised_json": "json",
            "same": "html",
            "grouped": "json",
        }.get(m)
        adjusted = m.startswith("revised_")

        def invoke(*args, packet=None):
            return json.loads(
                subprocess.check_output(
                    [sys.executable, "-I", "-B", kit.ZIP, *args],
                    input=c.compact(packet),
                    timeout=12,
                )
            )

        wait(epoch)
        allow = ["--one-change"] if adjusted else []
        lane["begin"] = invoke(
            "begin", home, "--guest-cart", "--recheck", *allow, packet=grant
        )
        for n in (0, 1):
            if n:
                due = lane["checks"][-1]["next"]
                if adjusted and correction.wait(max(0, (due - now()) / 1000)):
                    lane["revision"] = timed(
                        invoke,
                        "revise",
                        home,
                        "--schedule",
                        folder / ("revised." + kind),
                    )
                    due = lane["revision"]["result"]["next"]
                wait(due)
            args = ["--schedule", folder / ("starts." + kind)] if kind and not n else []
            r = invoke("tick", home, *args, "--lab", *map(str, public + private))
            lane["checks"].append(r)
            require(owners[m].deliver(r) == bool(r["alerts"]))

    require(now() < epoch)
    sampler = pool.submit(observe)
    timers = pool.submit(timer)
    tasks = [pool.submit(watch, m) for m in modes]
    try:
        if actual != planned:
            wait(at(2))
            rec["edit"] = schedule(actual)
            if case in ("delay", "early", "lost"):
                rec["new_pair"] = pair()
                rec["new_files"] = make(rec["new_pair"])
                for ext, body in rec["new_files"].items():
                    (folder / ("revised." + ext)).write_text(body)
                if case != "lost":
                    rec["provided"] = now()
                    correction.set()
        if actual:
            wait(at(worker) + 75)
            rec["start"] = timed(change, job="start")
            rec["active"] = timed(call, "cart:11")
            wait(at(actual[1] - 2))
            rec["last"] = timed(call, "cart:11")
            wait(at(actual[1]) + 100)
            rec["end"] = timed(change, job="end")
            wait(at(actual[1] + 1) + 100)
        else:
            wait(at(9))
        rec["after"] = timed(call, "cart:11")
        for task in tasks:
            task.result(timeout=25)
        rec["finish"] = now()
        wait(now() + 350)
    finally:
        stop.set()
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
        plugin = folder / "launch.php"
        plugin.write_bytes(kit.cart_only())
        call, change, read, pair = stack.enter_context(launch_store.store(plugin))
        change()
        port, ca = stack.enter_context(lab.agenda_store.live.guard.server(folder, call))
        public = stack.enter_context(lab.next_bridge.server(folder / "public", read))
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
            (RAW / ("launch-revised-" + case + ".json")).write_bytes(
                c.compact(row) + b"\n"
            )


if __name__ == "__main__":
    measure(sys.argv[1:])
