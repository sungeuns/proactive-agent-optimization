"""Compare three withdrawal paths after the same public Store API wake-up."""

import argparse
import json
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from itertools import pairwise
from pathlib import Path

from tools.cutoff_screen import Owner
from tools.sale_times import require

from . import next_live as t
from .counter_check import traffic
from .cutoff_check import HIGH, LOW
from .woo.screen import decode

MODES = ("warm", "zip", "wait")
REPORT = t.b.ROOT / "results/next-bridge.json"
c, n, now = t.c, t.n, t.now


@contextmanager
def server(folder, read):
    folder.mkdir(mode=0o700)
    ctx, _ = t.lab.tls(folder)

    class API(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            require(
                self.path == c.API + "products/11"
                and self.headers["Host"] == "offerwatch.invalid"
            )
            require(
                not any(
                    h in self.headers for h in ("Cookie", "Authorization", "Cart-Token")
                )
            )
            data = c.compact(read(True))
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(data)

    with ThreadingHTTPServer(("127.0.0.1", 0), API) as site:
        site.socket = ctx.wrap_socket(site.socket, server_side=True)
        thread = threading.Thread(target=site.serve_forever, daemon=True)
        thread.start()
        try:
            yield c.HTTPS(c.LAB, (site.server_port, str(folder / "cert.pem")))
        finally:
            site.shutdown()
            thread.join(5)


def measure():
    require(t.kit.package() == t.kit.ZIP.read_bytes())
    x = t.lab.x
    x.PANEL["clock_exact"] = ("OfferWatch  /  LEAD-B", "배송비 포함  100,000원")
    x.PANEL["clock_wrong"] = ("OfferWatch  /  LEAD-B", "배송비 포함  100,001원")
    with ExitStack() as stack:
        folder = Path(stack.enter_context(tempfile.TemporaryDirectory(dir="/tmp")))
        call, change, read = stack.enter_context(t.next_store.store())
        change()
        port, ca = stack.enter_context(t.next_store.live.guard.server(folder, call))
        network = int(port), ca
        public = stack.enter_context(server(folder / "public", read))
        pool = stack.enter_context(ThreadPoolExecutor(8))
        screens = [stack.enter_context(x.desktop()) for m in MODES]
        list(pool.map(lambda s: s.calibrate(prefix="clock_"), screens))
        data = {
            "kit": t.b.base.digest(t.kit.package()),
            "trials": [],
            "calibration": [{v: k for k, v in s.templates.items()} for s in screens],
        }
        for i in range(5):
            record = trial(i, folder, call, change, network, public, pool, screens)
            data["trials"].append(record)
            print(i, flush=True)
        data["public"] = public.traffic
    return data


def trial(i, folder, call, change, network, public, pool, screens):
    order = MODES[i % 3 :] + MODES[: i % 3]
    lanes = {m: {} for m in order}
    owners = {}
    homes = {m: folder / (str(i) + m) for m in order}
    for m, screen in zip(order, screens, strict=True):
        lane = lanes[m]
        lane["created"] = t.invoke(homes[m], "begin", t.grant("json", now()), network)[
            "created"
        ]

        def send(alert, duration, lane=lane, screen=screen):
            require(alert["total"] == 100000 and alert["sku"] == "LEAD-B")
            lane["sent"] = now()
            return screen.send("clock_exact", timeout=duration)

        def close(ident, lane=lane, screen=screen):
            screen.close(ident)
            lane["closed"] = now()

        owners[m] = Owner(send, close)

    epoch = (now() // 1000 + 3) * 1000
    marks = [[] for m in order]
    stop = threading.Event()

    def sample():
        wall, mono = now(), t.lab.x.ms()
        while not stop.is_set():
            t.lab.observe(screens, marks, epoch)
            time.sleep(0.01)
        t.lab.check_drift(wall, mono)

    def timers():
        while not stop.is_set():
            for a in owners.values():
                a.poll()
            time.sleep(0.009)

    def display(m):
        reply = t.invoke(homes[m], "hear", rec["notice"], network)
        lanes[m]["check"] = reply
        require(owners[m].deliver(reply))

    def cancel(m):
        lanes[m]["revoke"] = now()
        if m == "warm":
            reply = n.hear(homes[m], rec["void"])
        else:
            reply = t.invoke(homes[m], "hear", rec["void"], network)
        require(reply == {"state": "cancel", "alerts": [], "hide": [1]})
        owners[m].deliver(reply)

    rec = {"epoch": epoch, "lanes": lanes}
    watch = pool.submit(sample)
    timer = pool.submit(timers)
    try:
        t.wait(epoch)
        change(epoch // 1000, epoch // 1000 + 35)
        rec["before"] = call("cart:11")
        rec["notice"] = n.sample(c.LAB, 11, "LEAD-B", lambda o: public)
        require(rec["notice"])
        list(pool.map(display, order))
        t.wait(now() + 3600)
        rec["start"] = now()
        change()
        saved = rec["saved"] = now()
        rec["void"] = {
            "origin": c.LAB,
            "product": 11,
            "read": saved // 1000,
            "cancel": rec["notice"]["offer"]["instance"],
        }
        tasks = [pool.submit(cancel, m) for m in ("warm", "zip")]
        rec["after"] = call("cart:11")
        require(n.sample(c.LAB, 11, "LEAD-B", lambda o: public) is None)
        rec["confirmed"] = now()
        cancel("wait")
        for task in tasks:
            task.result(timeout=3)
        t.wait(now() + 400)
    finally:
        stop.set()
        timer.result(timeout=4)
        watch.result(timeout=4)
        for obj in owners.values():
            obj.stop()
    for m, f in zip(order, marks, strict=True):
        lanes[m]["frames"] = t.lab.encode(f)
    return rec


def grade(data):
    require(data["kit"] == t.b.base.digest(t.kit.package()))
    require(
        len(data["trials"]) == 5
        and len(data["public"]) == 10
        and len(data["calibration"]) == 3
    )
    for template in data["calibration"]:
        require(
            set(template) == {"wrong", "blank", "exact"}
            and len(set(template.values())) == 3
        )
        require(all(len(bytes.fromhex(h)) == 32 for h in template.values()))
    results = {m: [] for m in MODES}
    ids = set()
    for i, row in enumerate(data["trials"]):
        epoch, begin, saved, confirmed = (
            row[k] for k in ("epoch", "start", "saved", "confirmed")
        )
        require(
            row["before"] == LOW
            and row["after"] == HIGH
            and epoch < begin < saved < confirmed
        )
        require(tuple(row["lanes"]) == MODES[i % 3 :] + MODES[: i % 3])
        msg = n.unpack(row["notice"], t.grant("json", epoch), begin)
        require(
            msg["instance"] not in ids
            and msg["regular_at"] * 1000 >= epoch
            and msg["end"] == epoch // 1000 + 35
        )
        ids.add(msg["instance"])
        require(
            row["void"]
            == {
                "origin": c.LAB,
                "product": 11,
                "read": saved // 1000,
                "cancel": msg["instance"],
            }
        )
        act, after = data["public"][2 * i : 2 * i + 2]
        traffic([act], epoch, begin, [200])
        traffic([after], saved, confirmed, [200])
        for m, lane in row["lanes"].items():
            r = lane["check"]
            require(
                lane["created"] + n.SKEW < epoch
                and r["state"] == "checked"
                and r["values"] == [97500, 2500, 0, 100000]
            )
            traffic(r["traffic"], r["at"], r["checked"], [200, 200, 201])
            require(act[1] <= r["at"] <= r["checked"] <= lane["sent"] <= begin - 3500)
            require(n.same(msg, r["proof"]) and r["alerts"][0]["total"] == 100000)
            base = saved if m != "wait" else confirmed
            require(
                base <= lane["revoke"] < base + 100
                and lane["revoke"] <= lane["closed"] < r["alerts"][0]["hide_by"]
            )
            f = decode(lane["frames"])
            gaps = [v[0] - u[0] for u, v in pairwise(f)]
            require(
                0 < min(gaps) <= max(gaps) <= 100
                and f[0][1] == f[-1][1] == "blank"
                and f[0][0] < 0
            )
            require(all(s in ("exact", "blank") for _, s in f))
            hits = [ms + epoch for ms, s in f if s == "exact"]
            require(
                lane["sent"]
                <= hits[0]
                < begin - 3000
                < begin
                < hits[-1]
                <= lane["closed"] + 100
            )
            require(
                not any(hits[0] < ms + epoch < hits[-1] and s == "blank" for ms, s in f)
            )
            blank = next(ms + epoch for ms, s in f if ms + epoch > hits[-1])
            results[m].append(
                {"last": hits[-1] - saved, "blank": blank - saved, "gap": max(gaps)}
            )
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--measure", action="store_true")
    if parser.parse_args().measure:
        result = measure()
        raw = c.compact(result) + b"\n"
        (t.b.ROOT / "artifacts/next-bridge-latest.json").write_bytes(raw)
        grade(result)
        REPORT.write_bytes(raw)
    for m, values in grade(json.loads(REPORT.read_bytes())).items():
        print(m, [(r["last"], r["blank"]) for r in values])
