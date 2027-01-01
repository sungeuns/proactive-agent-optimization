"""Loopback-only seller for synthetic carts. All routes die with the temporary campaign."""

import json
import secrets
import subprocess
import tempfile
import threading
import time
from contextlib import closing
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from tools import offerwatch_renew_firstrecall as host

db, need = host.db, host.need
ROOT = Path(__file__).resolve().parents[1]
BROWSER = ROOT / "optional/catch_renew_firstrecall_live.cjs"
CLIENT = ROOT / "tools/offerwatch_renew_firstrecall.js"
PLAN = ROOT / "research/catch-renew-firstrecall-plan.ko.md"
SCHEDULE = (
    [("ok", p) for p in (20, 320, 140, 440, 260, 80, 380, 200)]
    + [("gap", p) for p in (50, 280)]
    + [("reload", 170)]
)


def sources():
    files = [Path(__file__), BROWSER, CLIENT, PLAN] + [
        Path(m.__file__) for m in (host, db, host.core, host.previous.offers.cli)
    ]
    return {str(f.relative_to(ROOT)): sha256(f.read_bytes()).hexdigest() for f in files}


def campaign(path):
    until = db.now() + 30000
    db.create(path, 5000, 2, 2, until, ttl=20000)
    entries = [
        [f"C{i}", *r, until]
        for i, r in enumerate(host.previous.offers.cli.SAMPLE["requests"])
    ]
    db.transact(path, "batch", {"entries": entries, "policy": "maximum"})
    return {
        f"slot{i}": db.transact(path, "take", {"cart": f"C{i}"}) for i in range(2, 6)
    }


class Request(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        server = self.server
        paths = self.path.split("/")
        if (
            len(paths) != 3
            or paths[1] not in server.urls
            or self.headers.get("Host") != server.origin
        ):
            return self.send_error(404)
        k, kind = server.urls[paths[1]], paths[2]
        try:
            if kind == "":
                self.body(
                    "text/html",
                    b'<!doctype html><html lang="ko"><meta charset="utf-8"><style>body{margin:14px;color:#123;font:20px sans-serif}p{margin:6px;background:#eee;padding:12px}</style><title>Recall</title><main></main></html>',
                )
            elif kind == "status":
                with closing(host.Reader(server.path, {k: server.slots[k]})) as reader:
                    self.body(
                        "application/json", host.encode(reader.read()[k]).encode()
                    )
            elif kind in ("signal", "html", "json"):
                self.events(k, kind)
            else:
                self.send_error(404)
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            return

    def body(self, mime, raw):
        self.send_response(200)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def events(self, k, kind):
        server = self.server
        self.send_response(200)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        last = None
        while True:
            with server.cond:

                def ready(last=last):
                    if server.shutdown_now:
                        return True
                    p = server.latest.get(k)
                    return (
                        not server.freeze
                        and p
                        and (
                            not last
                            or p[4] != last[4]
                            or (kind != "signal" and p[3] - last[3] >= 160)
                        )
                    )

                server.cond.wait_for(ready, timeout=1)
                if server.shutdown_now:
                    return
                if not ready():
                    continue
                last = server.latest[k]
            self.wfile.write(
                ("data: " + host.encode(last, kind == "html") + "\n\n").encode()
            )
            self.wfile.flush()
            if last[4] != "taken":
                with server.cond:
                    server.cond.wait_for(lambda: server.shutdown_now, timeout=10)
                return


class Seller(ThreadingHTTPServer):
    request_queue_size = 64
    daemon_threads = True

    def __init__(self, path):
        self.path = path
        self.slots = campaign(path)
        self.urls = {secrets.token_urlsafe(22): k for k in self.slots}
        self.latest = {}
        self.cond = threading.Condition()
        self.freeze = False
        self.shutdown_now = False
        self.stats = None
        super().__init__(("127.0.0.1", 0), Request)
        self.origin = "127.0.0.1:" + str(self.server_port)

    def monitor(self):
        with closing(host.Reader(self.path, self.slots)) as reader:
            while True:
                snapshot = reader.read()
                with self.cond:
                    if self.shutdown_now:
                        break
                    self.latest = snapshot
                    self.cond.notify_all()
                time.sleep(0.012)
            self.stats = [reader.probes, reader.queries]

    def open(self):
        self.workers = [
            threading.Thread(target=self.serve_forever, args=(0.03,), daemon=True),
            threading.Thread(target=self.monitor, daemon=True),
        ]
        for t in self.workers:
            t.start()
        with self.cond:
            need(self.cond.wait_for(lambda: bool(self.latest), timeout=5))
            return [
                {
                    "url": f"http://{self.origin}/{key}/",
                    "info": self.latest[k],
                    "amount": self.slots[k]["grant"]["amount"],
                }
                for key, k in self.urls.items()
            ]

    def set_freeze(self, value):
        with self.cond:
            self.freeze = value
            self.cond.notify_all()

    def finish(self):
        with self.cond:
            self.shutdown_now = True
            self.cond.notify_all()
        self.shutdown()
        for t in self.workers:
            t.join(timeout=5)
        need(self.stats is not None)
        self.server_close()


def trial(p, folder, case, phase):
    seller = Seller(folder / "test.db")

    def call(cmd):
        p.stdin.write(json.dumps(cmd) + "\n")
        p.stdin.flush()
        return json.loads(p.stdout.readline())

    try:
        sessions = seller.open()
        ready = call({"start": sessions})
        target = ready["start"] + 500 + phase
        time.sleep(max(0, (target - db.now()) / 1000))
        if case != "ok":
            seller.set_freeze(True)
        begin = db.now()
        result = db.transact(
            seller.path,
            "revise",
            {"revision": 0, "budget": 5000, "stockA": 1, "stockB": 1},
        )
        committed = db.now()
        resumed = None
        restored = None
        if case != "ok":
            time.sleep(0.85)
            resumed = db.now()
            seller.set_freeze(False)
        time.sleep(0.5 if case != "ok" else 1.1)
        cards = call({"stop": True})
        if case == "reload":
            restored = call({"reload": True})
        call({"close": True})
    finally:
        seller.finish()
    return {
        "case": case,
        "phase": phase,
        "ready": ready,
        "tickets": [x["info"] for x in sessions],
        "begin": begin,
        "commit": committed,
        "result": result,
        "resume": resumed,
        "cards": cards,
        "restored": restored,
        "sourceReads": seller.stats,
    }


def run():
    data = {"sources": sources(), "trials": []}
    with subprocess.Popen(
        ["node", BROWSER],
        cwd=ROOT,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ) as p:
        try:
            data["browser"] = json.loads(p.stdout.readline())
            for case, phase in SCHEDULE:
                with tempfile.TemporaryDirectory() as f:
                    data["trials"].append(trial(p, Path(f), case, phase))
            p.stdin.close()
            need(p.wait(timeout=15) == 0)
        finally:
            if p.poll() is None:
                p.terminate()
    need(sources() == data["sources"])
    return data


if __name__ == "__main__":
    print(json.dumps(run(), indent=2, ensure_ascii=False))
