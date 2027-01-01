"""Collect loopback restart observations without touching external shops or user agents."""

import json
import random
import secrets
import signal
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from hashlib import sha256
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from select import select

from tools import offerwatch_renew_firstreturn as app

from . import catch_renew_dropstart_woo as woo

ROOT = woo.ROOT
PLAN = ROOT / "research/catch-renew-firstreturn-plan.ko.md"
OUT = ROOT / "results/measured/catch-renew-firstreturn.json"
AGENT = Path(__file__).with_name("catch_renew_firstreturn_agent.py")
SCREEN = AGENT.with_name("catch_renew_firstreturn_screen.cjs")
WORK = ROOT / "artifacts/ow-firstreturn"
ARMS = ("html", "json", "history", "packed", "markup", "steps")


def sources():
    return woo.sources() | {
        str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest()
        for p in (
            PLAN,
            AGENT,
            SCREEN,
            Path(__file__).resolve(),
            ROOT / "tools/offerwatch_renew_firstreturn.py",
            AGENT.with_name("catch_renew_firstreturn_live.py"),
            AGENT.with_name("catch_renew_firstreturn_live.php"),
            AGENT.with_name("catch_renew_firstpage_live.py"),
            AGENT.with_name("catch_renew_firstpage_live.php"),
        )
    }


def design(n):
    cases = [
        (rank, delay, state)
        for rank in (1, 60, 101)
        for delay in (40, 120)
        for state in ("fresh", "again")
    ]
    cases.extend((60, 40, s) for s in ("same", "lower", "fee", "stock", "off"))
    rng = random.Random(354)
    rng.shuffle(cases)
    rows = []
    for rank, delay, state in cases:
        order = list(ARMS)
        rng.shuffle(order)
        rows.append(
            {
                "shop": n,
                "rank": rank,
                "lag": delay,
                "state": state,
                "limit": 450,
                "order": order if n == 1 else order[::-1],
            }
        )
    yield from (rows if n == 1 else rows[::-1])


def now():
    return time.time_ns() // 1000000


def body(obj):
    return (
        obj if isinstance(obj, str) else json.dumps(obj, separators=(",", ":"))
    ).encode()


def pages(initial, edit):
    entries = edit["changes"]
    prices = [initial["price"]] + [p for sku, p in entries if sku == "OW-D"]
    summary = app.publish("demo", "OW-D", 1, prices)
    badge = (
        '<section data-ow-return="'
        + escape(app.encode(summary), quote=True)
        + '">'
        + edit["html"]
        + "</section>"
    )
    out = {
        "html": edit["html"],
        "json": {"price": edit["price"], "currency": "KRW"},
        "steps": summary,
        "markup": badge,
        "packed": {"after": 0, "through": len(entries), "changes": entries},
    }
    for i in range(0, len(entries), 20):
        out[f"page/{i}"] = {
            "after": i,
            "through": len(entries),
            "changes": entries[i : i + 20],
        }
    return {k: body(v) for k, v in out.items()}


@contextmanager
def shop():
    name = woo.gate.SCRIPT
    script = (ROOT / name).read_text()
    src = "optional.catch_renew_crossing_woo_live"
    if script.count(src) != 1:
        raise ValueError("sandbox mismatch")
    with subprocess.Popen(
        [
            "sh",
            "-c",
            script.replace(src, "optional.catch_renew_firstreturn_live"),
            name,
        ],
        cwd=ROOT,
        env={"PATH": "/usr/bin:/bin"},
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        bufsize=1,
    ) as proc:
        try:
            if (
                not select([proc.stdout], [], [], 120)[0]
                or proc.stdout.readline() != "ready\n"
            ):
                raise RuntimeError("shop not ready")
            yield woo.Merchant(proc)
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        if proc.returncode:
            raise RuntimeError("store shutdown")


def agent(cfg):
    return subprocess.Popen(
        [sys.executable, "-I", "-B", "-S", AGENT],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        bufsize=1,
    )


@contextmanager
def child(cfg):
    with agent(cfg) as proc:
        proc.stdin.write(json.dumps(cfg))
        proc.stdin.close()
        try:
            yield proc
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()


def measure(store, browser):
    folder = WORK
    lock = threading.Lock()
    data = {}
    token = secrets.token_hex(24)
    prefix = "/" + token + "/"

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            if not self.path.startswith(prefix):
                self.send_error(404)
                return
            route = self.path[len(prefix) :]
            if route == "live":
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"ready\n")
                self.wfile.flush()
                if self.connection.recv(1) == b"":
                    data["disconnected"].set()
                return
            time.sleep(data["lag"] / 1000)
            if route.startswith("cart/") and route[5:] in ARMS:
                with lock:
                    quote = store._send("quote", None) | {
                        "store": "demo",
                        "sku": "OW-D",
                        "last": 3,
                        "units": 1,
                        "currency": "KRW",
                        "validUntil": data["until"],
                    }
                    data["carts"].append([route[5:], quote])
                raw = body(quote)
            elif route in data["pages"]:
                raw = data["pages"][route]
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header(
                "Content-Type",
                "text/html" if route in ("html", "markup") else "application/json",
            )
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

    def show(msg, reply=False):
        browser.stdin.write(json.dumps(msg) + "\n")
        browser.stdin.flush()
        if reply:
            return json.loads(browser.stdout.readline())
        return None

    def one(case, td):
        data.clear()
        data.update(lag=case["lag"], disconnected=threading.Event(), carts=[])
        initial = store._send("seed", case["state"])
        cfg = {
            "port": server.server_port,
            "path": token,
            "order": case["order"],
            "folder": td,
        }
        with child(cfg | {"op": "enroll", "price": initial["price"]}) as old:
            enrolled = json.loads(old.stdout.readline())["ready"]
            old.kill()
            app.need(old.wait(timeout=6) == -signal.SIGKILL)
            app.need(data["disconnected"].wait(6))
            killed = now()
        if case["state"] == "off":
            with child(cfg | {"op": "stop"}) as stop:
                app.need(stop.wait(timeout=6) == 0)
        edit = store._send("edit", case["rank"])
        data["pages"] = pages(initial, edit)
        data["until"] = now() + 30000
        app.need(show({"start": True}, True) == {"ready": True})
        records = {}
        for mode in ("resume", "repeat"):
            began = now()
            obs = {}
            with child(cfg | {"op": mode}) as run:
                for line in run.stdout:
                    row = json.loads(line)
                    k = row.pop("arm")
                    app.need(k not in obs)
                    row["bytes"] = sum(t[-1] for t in row["trace"])
                    row["pages"] = sum(
                        not t[0].startswith("cart/") for t in row["trace"]
                    )
                    row["ms"] = None
                    obs[k] = row
                    if row["action"]["status"] == "card":
                        show({"key": k, "amount": row["action"]["amount"]})
                app.need(run.wait(timeout=6) == 0 and set(obs) == set(ARMS))
            app.need(
                not records
                or not any(a["action"]["status"] == "card" for a in obs.values())
            )
            if mode == "resume":
                for card in show({"end": True}, True):
                    arm = obs[card["key"]]
                    arm.update(ms=card["shown"] - began, display=card)
                records.update(restart=began, arms=obs, first_carts=data["carts"][:])
            else:
                records.update(retry=began, repeat=obs, retry_carts=data["carts"])
            data["carts"] = []
        del edit["changes"]
        return (
            case
            | records
            | {"initial": initial, "enrolled": enrolled, "killed": killed, "edit": edit}
        )

    class Server(ThreadingHTTPServer):
        request_queue_size = 32

    with Server(("127.0.0.1", 0), Handler) as server:
        listener = threading.Thread(target=server.serve_forever, daemon=True)
        listener.start()
        try:

            def run(case):
                with tempfile.TemporaryDirectory(dir=folder) as td:
                    return one(case, td)

            yield run
        finally:
            server.shutdown()
            listener.join()


def capture():
    doc = {"sources": sources(), "rows": []}
    with subprocess.Popen(
        ["node", SCREEN],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        bufsize=1,
    ) as browser:
        try:
            doc.update(json.loads(browser.stdout.readline()))
            for n in (1, 2):
                with shop() as store, contextmanager(measure)(store, browser) as run:
                    for case in design(n):
                        row = run(case)
                        print(
                            n,
                            case["state"],
                            case["rank"],
                            case["lag"],
                            [row["arms"][k]["ms"] for k in ARMS],
                            flush=True,
                        )
                        doc["rows"].append(row)
        finally:
            browser.stdin.close()
            try:
                browser.wait(timeout=10)
            except subprocess.TimeoutExpired:
                browser.kill()
                browser.wait()
        app.need(browser.returncode == 0)
    app.need(doc["sources"] == sources())
    return doc


if __name__ == "__main__":
    WORK.mkdir(exist_ok=True, parents=True)
    raw = body(capture()) + b"\n"
    path = WORK / (sha256(raw).hexdigest() + ".json")
    path.write_bytes(raw)
    print(path.relative_to(ROOT))
