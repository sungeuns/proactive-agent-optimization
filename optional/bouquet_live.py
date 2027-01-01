"""Identical three-product GETs, real guest carts and separately calibrated notification screens."""

import json
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from tools import bouquet as b
from tools import bouquet_kit as kit
from tools.sale_times import require

from . import bouquet_store as fixture

lab = fixture.guard.b.lab
c, wait, now = b.c, fixture.guard.b.wait, b.c.millis
RAW = kit.ROOT / "artifacts/bouquet-latest.json"
REPORT = kit.ROOT / "results/bouquet-live.json"
MODES = ("html", "native", "remember", "end", "fresh", "tag", "api", "second", "sweep")
# Regular, old, short, new, re-opened, date correction, public overage, hidden fee.
CASES = {
    "mixed": "OSN",
    "old": "ON-",
    "short": "SN-",
    "simple": "--N",
    "return": "RN-",
    "date": "DN-",
    "reverse": "NNN",
    "fee": "FN-",
    "cap": "X--",
    "steady": "OOO",
    "empty": "---",
}
KEYS = (10, 11, 12)


def grant(epoch, case):
    ids = KEYS[::-1] if case == "reverse" else KEYS
    start = epoch // 1000
    return {
        "origin": c.LAB,
        "watch": [[i, "LEAD-" + chr(i + 55), 100000] for i in ids],
        "shipping": 2500,
        "lead": 7,
        "times": [start + 6],
        "until": start + 22,
    }


@contextmanager
def collection(folder, read, query=fixture.QUERY):
    folder.mkdir()
    ctx, _ = lab.tls(folder)

    class Server(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            require(
                self.path == c.API + "products?" + query
                and self.headers["Host"] == "offerwatch.invalid"
            )
            require(
                not any(
                    h in self.headers
                    for h in ("Cookie", "Authorization", "Cart-Token", "Referer")
                )
            )
            data = c.compact(read())
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

    with ThreadingHTTPServer(("127.0.0.1", 0), Server) as site:
        site.socket = ctx.wrap_socket(site.socket, server_side=True)
        thread = threading.Thread(target=site.serve_forever, daemon=True)
        thread.start()
        try:
            yield [str(site.server_port), str(folder / "cert.pem")]
        finally:
            site.shutdown()
            thread.join(5)


def invoke(home, mode, network, p=None):
    flags = ["--lab", *network]
    if p:
        flags += [
            "--guest-cart",
            "--share-list",
            "--reader",
            "api" if mode == "second" else mode,
        ]
        if mode == "second":
            flags.append("--second-cart")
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


def calibrate(screen):
    blank = screen.stable()
    screen.templates = {blank: "blank"}
    for name in ("A", "B", "C", "wrong", "C", "B", "A"):
        handle = screen.send("bouquet_" + name)
        key = screen.stable(blank)
        require(screen.templates.get(key, name) == name)
        screen.templates[key] = name
        screen.close(handle)
        require(screen.stable(key) == blank)
    require(len(screen.templates) == 5)
    screen.check()


def trial(folder, case, order, shop, network, pool, screens):
    call, change, _ = shop
    spec = CASES[case]
    clear = lambda i: [i, None, None, None]
    change([clear(i) for i in KEYS])
    epoch = (now() // 1000 + 3) * 1000
    base = epoch // 1000
    lanes = {m: {} for m in order}
    row = {"epoch": epoch, "lanes": lanes}

    def timed(fn, *args):
        start = now()
        reply = fn(*args)
        return {"before": start, "completed": now(), "result": reply}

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
        lane["begin"] = timed(invoke, home, m, network, grant(epoch, case))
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
        if "R" in spec:
            wait(epoch + 1700)
            row["clear"] = timed(change, [clear(10)])
        wait(epoch + 3050)
        edits = [
            [i, base + 3, base + (12 if k == "S" else 19), 97501 if k == "X" else 97500]
            for i, k in zip(KEYS, spec, strict=True)
            if k in "SNRDFX"
        ]
        row["edit"] = timed(change, edits, "F" in spec)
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
        private = stack.enter_context(fixture.guard.server(folder, shop[0]))
        public = stack.enter_context(collection(folder / "public", shop[2]))
        network = public + private
        pool = stack.enter_context(ThreadPoolExecutor(16))
        screens = [stack.enter_context(x.desktop()) for _ in MODES]
        list(pool.map(calibrate, screens))
        result = {
            "kit": lab.digest(kit.package()),
            "calibration": [{v: k for k, v in h.templates.items()} for h in screens],
            "cases": {},
        }
        for i, case in enumerate(CASES):
            pos = i % len(MODES)
            order = MODES[pos:] + MODES[:pos]
            row = trial(folder, case, order, shop, network, pool, screens)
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
