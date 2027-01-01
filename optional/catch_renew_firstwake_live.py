"""A seller changes delivery rules privately. Independent local clients choose check times."""

import json
import queue
import random
import socket
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_firstinbox_store_live as store
from . import catch_renew_firstwake_client as a

runtime = store.runtime
need, now = a.need, a.now
BASE = (110000, 5000)
CASES = [
    "regular",
    "quiet",
    "late",
    "quietLate",
    "early",
    "extra",
    "short",
    "over",
    "cancel",
]


def schedule(zone, start):
    keys = list(CASES)
    random.Random(361 + int(zone == "Asia/Seoul")).shuffle(keys)
    cases = []

    def row(at, terms):
        return {
            "from": at // 1000,
            "freeFrom": terms[0],
            "delivery": terms[1],
            "coupon": 0,
            "through": 0,
        }

    steps = [row(start, BASE)]
    for i, key in enumerate(keys):
        base = start + i * 12000
        late = key in ("late", "quietLate")
        due = base + (2000 if late else 6000 if key == "early" else 3000)
        actual = base + {"early": 2600, "extra": 4400}.get(key, 5300 if late else 3000)
        duration = 1300 if key == "short" else 3000
        terms = (110000, 1) if key == "over" else (99000, 5000)
        if key != "extra":
            steps.extend(
                [row(due, terms), row(due + (1000 if key == "short" else 3000), BASE)]
            )
        cases.append(
            {
                "case": key,
                "target": actual,
                "restore": actual + duration,
                "rates": list(terms),
            }
        )
    return cases, {
        "store": "trial",
        "asof": start // 1000,
        "until": start // 1000 + 108,
        "steps": steps,
    }


def emit(doc):
    print(json.dumps(doc, separators=(",", ":")), flush=True)


def screen(card):
    emit({"screen": card})
    return json.loads(sys.stdin.readline())


def quote(raw, at, stop):
    price, discount, fee, total, errors = raw[-1][0]
    need(
        raw[3] == [200]
        and not discount
        and not errors
        and price == 100000
        and price + fee == total
    )
    return {
        "store": "trial",
        "sku": "INBOX-0",
        "price": price,
        "fee": fee,
        "total": total,
        "stock": True,
        "quantity": 1,
        "currency": "KRW",
        "checked": at,
        "expires": min(stop, at + 1100),
        "errors": errors,
    }


def frame(msg):
    return b"data: " + json.dumps(msg, separators=(",", ":")).encode() + b"\n\n"


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def answer(self, data, mime="application/json"):
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        _, op, bucket = self.path.split("/")
        s = self.server
        if op == "watch":
            q = s.wires[bucket]
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            while (msg := q.get(timeout=135)) is not None:
                self.wfile.write(frame(msg))
                self.wfile.flush()
        elif op == "calendar":
            self.answer(
                a.pulse.plan.render(s.plan, bucket).encode(),
                "text/html" if bucket == "html" else "application/json",
            )
        else:
            need(op == "cart" and bucket in a.MODES)
            at = now()
            raw = s.call("return", slot=0, client=bucket)
            end = now()
            s.logs[bucket].append({"at": at, "end": end, "raw": raw})
            self.answer(json.dumps(quote(raw, end, s.stop)).encode())

    def do_POST(self):
        need(self.path == "/paint" and 0 < int(self.headers["Content-Length"]) < 1024)
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        with self.server.screen:
            self.answer(json.dumps(screen(body)).encode())


class Shop(ThreadingHTTPServer):
    request_queue_size = 48


def wait(t):
    time.sleep(max(0, (t - now()) / 1000))


def operate(s, cases, zone):
    seq = 0

    def signal(at, lost):
        nonlocal seq
        seq += 1
        if not lost:
            for q in s.wires.values():
                q.put({"store": "trial", "seq": seq, "at": at})

    for c in cases:
        key = c["case"]
        print(zone, key, file=sys.stderr, flush=True)
        wait(c["target"])
        c["began"] = now()
        if key != "cancel":
            need(
                s.call("edit", min=c["rates"][0], cost=c["rates"][1], short=False)
                == [True]
            )
        c["saved"] = now()
        if key != "cancel":
            signal(c["saved"], key in ("quiet", "quietLate"))
        c["truth"] = s.call("fresh", slot=0, client="truth")
        c["confirmed"] = now()
        wait(c["restore"])
        c["cut"] = now()
        if key != "cancel":
            need(s.call("edit", min=BASE[0], cost=BASE[1], short=False) == [True])
        c["restored"] = now()
        if key != "cancel":
            signal(c["restored"], False)
        c["after"] = s.call("read")
    wait(s.stop)


def series(ask, zone):
    def call(op, **opts):
        return ask("firstinbox", op=op, **opts)

    shop = {"versions": ask("versions"), "seed": call("seed", prices=[100000])}
    need(call("edit", min=BASE[0], cost=BASE[1], short=False) == [True])
    shop["public"] = call("read")
    shop["enroll"] = {m: call("prime", slot=0, client=m) for m in a.MODES}
    need(
        all(
            raw[-1] == [[100000, 0, 5000, 105000, []]]
            for raw in shop["enroll"].values()
        )
    )
    need(screen({"reset": True}) is True)
    start = shop["start"] = (now() // 1000 + 5) * 1000
    cases, doc = schedule(zone, start)
    shop["cases"] = cases
    shop["phase"] = 200 if zone == "UTC" else 700
    with Shop(("127.0.0.1", 0), Handler) as s, ExitStack() as stack:
        s.stop = start + 108000
        s.plan = doc
        s.logs = shop["logs"] = {m: [] for m in a.MODES}
        s.wires = {m: queue.Queue() for m in a.WIRES}
        s.call = call
        s.screen = threading.Lock()
        thread = threading.Thread(target=s.serve_forever, daemon=True)
        thread.start()
        procs = {}
        try:
            for mode in a.MODES:
                out = stack.enter_context(tempfile.TemporaryFile())
                proc = subprocess.Popen(
                    [sys.executable, "-B", "-S", "-m", a.__name__],
                    stdin=subprocess.PIPE,
                    stdout=out,
                )
                procs[mode] = (proc, out)
                proc.stdin.write(
                    json.dumps(
                        {
                            "port": s.server_port,
                            "mode": mode,
                            "start": start,
                            "stop": s.stop,
                            "phase": shop["phase"],
                            "prior": 105000,
                        }
                    ).encode()
                    + b"\n"
                )
                proc.stdin.close()
            operate(s, cases, zone)
        finally:
            for q in s.wires.values():
                q.put(None)
            s.shutdown()
            thread.join()
            for proc, out in procs.values():
                if now() < s.stop and proc.poll() is None:
                    proc.terminate()
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
        shop["clients"] = {}
        for m, (p, f) in procs.items():
            need(p.returncode == 0)
            f.seek(0)
            shop["clients"][m] = json.load(f)
    shop["orders"] = call("end")[0]
    return shop


def measure(zone):
    src = (runtime.HERE / "bootstrap.php").read_text()
    tag = "if ($role==='discovery') {"
    boot = "require ABSPATH.'wp-settings.php';"
    if src.count(tag) != 1 or src.count(boot) != 1:
        raise RuntimeError("Unexpected lab bootstrap")
    src = src.replace(
        boot,
        "if ($role==='firstinbox') $_SERVER['REQUEST_URI']='/wp-json/wc/store/v1/'.($input['op']==='read'?'products':'cart');\n"
        + boot,
    )
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        (folder / "bootstrap.php").write_text(
            src.replace(
                tag, "if ($role==='firstinbox') require __DIR__.'/store.php';\n" + tag
            )
        )
        bridge = (
            Path(__file__).with_name("catch_renew_firstinbox_store.php").read_text()
        )
        for old, new in [
            ("function ib_cart($slot,$op)", "function ib_cart($slot,$op,$who)"),
            ('"/guest-$slot"', '"/guest-$slot-$who"'),
            (
                "ib_cart($input['slot'],$op)",
                "ib_cart($input['slot'],$op,$input['client'])",
            ),
            (
                "$out=[];",
                "ib_ok(wc_get_product($id)->is_in_stock() && wc_get_product($id)->get_sku()==='INBOX-0'); $out=[];",
            ),
        ]:
            need(bridge.count(old) == 1)
            bridge = bridge.replace(old, new)
        (folder / "store.php").write_text(bridge)
        with (
            patch.object(runtime, "HERE", folder),
            runtime.store(zone, bytecode=True) as ask,
        ):
            return series(ask, zone)


if __name__ == "__main__":
    if Path.cwd() != Path("/lab") or socket.if_nameindex() != [(1, "lo")]:
        raise RuntimeError("Use the isolated lab")
    for zone in ("UTC", "Asia/Seoul"):
        emit({"finished": measure(zone)})
