"""A loopback HTTPS seller, per-product quotes and six private display lanes."""

import base64
import gzip
import hashlib
import http.client
import json
import ssl
import sys
import time
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from tools import offerwatch_catch_field_cases as cases
from tools import offerwatch_catch_sync_lab as net

from . import catch_signal_screen as screen

app = cases.app
agent = app.agent
need = cases.need
ROOT = Path(__file__).resolve().parents[1]
FILE = ROOT / "results/measured/catch-field.json"
PLAN = ROOT / "research/catch-field-plan.ko.md"


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def sources():
    paths = [Path(__file__), PLAN] + [
        Path(m.__file__)
        for m in (
            app,
            agent,
            app.delta,
            cases,
            screen,
            screen.native,
            screen.finish,
            net,
        )
    ]
    return {str(f.relative_to(ROOT)): digest(f.read_bytes()) for f in paths}


class Merchant:
    def prepare(self, name, t):
        self.name = name
        self.fixture = cases.fixture(name, t)
        self.bodies = {k: cases.body(self.fixture, k) for k in cases.MODES}

    def __call__(self, env, start):
        need(
            env["REQUEST_METHOD"] == "GET"
            and env["REMOTE_ADDR"] == "127.0.0.1"
            and not env["QUERY_STRING"]
        )
        path = env["PATH_INFO"]
        if path.startswith("/check/"):
            sku = path[7:]
            need(sku in self.fixture[-1]["order"])
            q = cases.quote(
                self.name, self.fixture[1], self.fixture[2], sku, screen.now()
            )
            body = agent.encode(q)
            mime = "application/json"
        else:
            need(path.startswith("/offers/"))
            kind = path[8:]
            need(kind in self.bodies)
            body = self.bodies[kind]
            mime = (
                "text/html"
                if kind.startswith("html")
                else "application/ld+json"
                if kind.startswith("jsonld")
                else "application/json"
            )
        data = gzip.compress(body, compresslevel=6, mtime=0)
        start(
            "200 OK",
            [
                ("Content-Length", str(len(data))),
                ("Content-Type", mime + "; charset=utf-8"),
                ("Content-Encoding", "gzip"),
                ("Cache-Control", "no-store"),
            ],
        )
        return [data]


def get(service, context, path):
    now = screen.now()
    conn = http.client.HTTPSConnection(
        "127.0.0.1",
        int(service.origin.removeprefix("https://127.0.0.1:")),
        timeout=3,
        context=context,
    )
    try:
        conn.request("GET", path, headers={"Accept-Encoding": "gzip"})
        response = conn.getresponse()
        need(
            response.status == 200 and response.getheader("Content-Encoding") == "gzip"
        )
        packed = response.read(agent.LIMIT + 1)
        need(0 < len(packed) <= agent.LIMIT)
        raw = gzip.decompress(packed)
        return raw, {
            "start": now,
            "received": screen.now(),
            "bytes": len(raw),
            "gzip": len(packed),
            "sha256": digest(raw),
        }
    finally:
        conn.close()


def attempt(name, t, lane, panels, station, context):
    previous, _, _, interest = cases.fixture(name, t)
    kind = "html" if lane == "all" else lane
    raw, read = get(station, context, "/offers/" + kind)
    public = cases.resolve(raw, previous, lane)
    log = {"read": read, "asof": screen.now(), "quotes": []}

    def checkout(sku):
        raw_quote, info = get(station, context, "/check/" + sku)
        q = agent.read(raw_quote)
        reply = {"quote": q, "now": screen.now(), "consent": name != "cancel"}
        log["quotes"].append([info, reply])
        return reply

    result = app.trial(
        previous, public, interest, 10 if lane == "all" else 1, log["asof"], checkout
    )
    log["result"] = result
    if result["card"]:
        log["id"] = panels.send(lane, result["card"])
    return log


def wait_until(value):
    time.sleep(max(0, value - screen.now()) / 1000)


def measure(names):
    seller = Merchant()
    doc = {"sources": sources(), "waves": []}
    with (
        net.host("Field", None, app=seller) as station,
        screen.Screens(cases.MODES, sku=cases.SKU) as panels,
        ThreadPoolExecutor(max_workers=len(cases.MODES)) as pool,
    ):
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.load_verify_locations(cadata=station.ca.decode("ascii"))
        doc["templates"] = panels.templates
        for name in names:
            t = (screen.now() + 1500) // 1000
            seller.prepare(name, t)
            panels.start()
            wait_until(t * 1000 + 100)
            jobs = {
                lane: pool.submit(attempt, name, t, lane, panels, station, context)
                for lane in cases.MODES
            }
            logs = {k: j.result() for k, j in jobs.items()}
            wait_until(t * 1000 + 5120)
            frames = panels.finish()
            print(
                name,
                [r["ms"] for r in frames.values()],
                max(f["gap"] for f in frames.values()),
                flush=True,
            )
            doc["waves"].append(
                {
                    "t": t,
                    "name": name,
                    "logs": logs,
                    "frames": base64.b64encode(
                        zlib.compress(agent.encode(frames))
                    ).decode(),
                }
            )
    need(doc["sources"] == sources())
    return doc


if __name__ == "__main__":
    need(sys.argv[1:] in (["--measure"], ["--replay"], ["--smoke"]))
    names = ("rank10", "first_last") if "--smoke" in sys.argv else cases.CASES
    doc = measure(names)
    if "--measure" in sys.argv:
        with FILE.open("x") as f:
            json.dump(doc, f, separators=(",", ":"), sort_keys=True)
            f.write("\n")
    if "--replay" in sys.argv:
        from .catch_field import verify

        verify(doc)
