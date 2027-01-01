"""Matched product, empty cart, add and display observations for the local packing experiment."""

import json
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path

from tools import packing as p
from tools import packing_kit as kit
from tools.sale_times import require

from . import bouquet_live as base
from . import packing_store as fixture

b, c, wait, now, lab = base.b, base.c, base.wait, base.now, base.lab
RAW = kit.ROOT / "artifacts/packing-latest.json"
REPORT = kit.ROOT / "results/packing-live.json"
MODES = (*p.MODES, "rescue")
# N = new, O = prior sale, L = lower product price. Each digit is a fee band.
CASES = {
    "waive": ("NNN", "200", "read", "000"),
    "late": ("NNN", "200", "add", "000"),
    "raise": ("NNN", "000", "read", "200"),
    "other": ("NNN", "000", "add", "002"),
    "one": ("NNN", "200", None, None),
    "pair": ("NNN", "220", None, None),
    "low": ("LNN", "200", None, None),
    "prior": ("ONN", "020", None, None),
    "reverse": ("NNN", "001", None, None),
    "plain": ("NNN", "000", None, None),
    "all": ("NNN", "212", None, None),
    "steady": ("OOO", "000", None, None),
    "empty": ("---", "000", None, None),
}
KEYS = base.KEYS


def fees(pattern):
    return [[0, 1, 2200][int(k)] for k in pattern]


def timed(fn, *args):
    start = now()
    value = fn(*args)
    return {"before": start, "completed": now(), "result": value}


class Gate:
    """Change one fee only after every initial response in the requested stage was computed."""

    def __init__(self, shop):
        self.shop = shop
        self.step = self.barrier = None

    def arm(self, row, step, pattern):
        def switch():
            row["switch"] = timed(self.shop[3], fees(pattern))

        self.step = step
        self.barrier = (
            threading.Barrier(len(MODES), action=switch, timeout=4) if step else None
        )

    def pause(self, kind):
        if self.step == kind and self.barrier:
            barrier = self.barrier
            barrier.wait()
            self.step = None

    def read(self):
        result = self.shop[2]()
        self.pause("read")
        return result

    def private(self, cmd, challenge=None):
        result = self.shop[0](cmd, challenge)
        if cmd[2].endswith("/add-item"):
            self.pause("add")
        return result


base_grant = base.grant


def invoke(home, mode, network, p=None):
    flags = ["--lab", *network]
    if p:
        flags += [
            "--guest-cart",
            "--share-list",
            "--control",
            "cart" if mode == "rescue" else mode,
        ]
        if mode == "rescue":
            flags.append("--second-cart-on-rerank")
    return json.loads(
        subprocess.check_output(
            [
                sys.executable,
                "-I",
                "-B",
                kit.ZIP,
                "begin" if p else "tick",
                home,
                *flags,
            ],
            input=c.compact(p),
            timeout=17,
        )
    )


def trial(folder, case, order, gate, network, pool, screens):
    call, change, _, assign = gate.shop
    spec, initial, step, after = CASES[case]
    clear = lambda i: [i, None, None, None]
    change([clear(i) for i in KEYS])
    epoch = (now() // 1000 + 3) * 1000
    base = epoch // 1000
    lanes = {m: {} for m in order}
    row = {"epoch": epoch, "lanes": lanes}

    row["initial"] = timed(assign, fees(initial))
    gate.arm(row, step, after)
    old = [
        [i, base - 15, base + 19, 97500]
        for i, k in zip(KEYS, spec, strict=True)
        if k in "ORD"
    ]
    row["prior"] = timed(change, old)
    owners = {}
    for m, screen in zip(order, screens, strict=True):
        lane = lanes[m]

        def send(alert, duration, screen=screen, lane=lane):
            require(
                alert["total"] == 100000
                and alert["sku"] in ("LEAD-A", "LEAD-B", "LEAD-C")
            )
            lane["sent"] = now()
            return screen.send("bouquet_" + alert["sku"][-1], timeout=duration)

        def close(handle, screen=screen, lane=lane):
            screen.close(handle)
            lane["closed"] = now()

        owners[m] = b.Display(send, close)
    marks = [[] for _ in order]
    stop = threading.Event()

    def observe():
        wall, mono = now(), lab.x.ms()
        while not stop.is_set():
            lab.observe(screens, marks, epoch)
            time.sleep(0.016)
        lab.check_drift(wall, mono)

    def timers():
        while not stop.is_set():
            for owner in owners.values():
                owner.poll()
            time.sleep(0.009)

    def worker(m):
        lane, home = lanes[m], folder / (case + m)
        require(now() < epoch)
        wait(epoch)
        lane["begin"] = timed(invoke, home, m, network, base_grant(epoch, case))
        wait(epoch + 6000)
        lane["tick"] = timed(invoke, home, m, network)
        outcome = lane["tick"]["result"]
        lane["display"] = owners[m].deliver(outcome)

    def carts():
        return list(pool.map(lambda i: timed(call, "cart:" + str(i)), KEYS))

    sampler = pool.submit(observe)
    timer = pool.submit(timers)
    jobs = [pool.submit(worker, m) for m in order]
    try:
        wait(epoch + 3050)
        edits = [
            [i, base + 3, base + 19, 95300 if k == "L" else 97500]
            for i, k in zip(KEYS, spec, strict=True)
            if k in "NL"
        ]
        row["edit"] = timed(change, edits)
        row["truth"] = carts()
        wait(epoch + 13000)
        row["last"] = carts()
        for task in jobs:
            task.result(timeout=15)
        wait(epoch + 20200)
        row["after"] = carts()
        row["finish"] = now()
        wait(row["finish"] + 300)
    finally:
        stop.set()
        timer.result(timeout=4)
        sampler.result(timeout=4)
        for o in owners.values():
            o.stop()
    for m, series in zip(order, marks, strict=True):
        lanes[m]["frames"] = lab.encode(series)
    return row


def measure():
    require(kit.ZIP.read_bytes() == kit.package())
    x = lab.x
    for k in ("A", "B", "C", "wrong"):
        x.PANEL["bouquet_" + k] = (
            "OfferWatch  /  LEAD-" + ("A" if k == "wrong" else k),
            "배송비 포함  100,00" + ("1" if k == "wrong" else "0") + "원",
        )
    with ExitStack() as stack:
        folder = Path(stack.enter_context(tempfile.TemporaryDirectory(dir="/tmp")))
        shop = stack.enter_context(fixture.store())
        gate = Gate(shop)
        private = stack.enter_context(base.fixture.guard.server(folder, gate.private))
        public = stack.enter_context(base.collection(folder / "public", gate.read))
        network = public + private
        pool = stack.enter_context(ThreadPoolExecutor(16))
        screens = [stack.enter_context(x.desktop()) for _ in MODES]
        list(pool.map(base.calibrate, screens))
        result = {
            "kit": lab.digest(kit.package()),
            "calibration": [{v: k for k, v in h.templates.items()} for h in screens],
            "cases": {},
        }
        for i, case in enumerate(CASES):
            pos = i % len(MODES)
            order = MODES[pos:] + MODES[:pos]
            row = trial(folder, case, order, gate, network, pool, screens)
            result["cases"][case] = row
            data = c.compact(result)
            require(
                b"Cart-Token" not in data
                and b'"token"' not in data
                and RAW.resolve() == RAW
            )
            RAW.write_bytes(data + b"\n")
            print(
                case,
                {
                    m: [x["item"] for x in l["tick"]["result"]["attempts"]]
                    for m, l in row["lanes"].items()
                },
                [
                    (m, k)
                    for m, l in row["lanes"].items()
                    for j, k in l["frames"]["states"]
                    if k in ("unknown", "wrong")
                ],
                flush=True,
            )


if __name__ == "__main__":
    measure()
