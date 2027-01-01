"""Replay the verified price-only projections over a local HTTP socket."""

import json
import socket
import socketserver
import tempfile
import threading
from collections import Counter
from hashlib import sha256
from http.server import BaseHTTPRequestHandler
from pathlib import Path

from tools import offerwatch_renew_firstfleet_stream as feed

from . import catch_renew_firstwire_trace as wire

need = feed.need
SHOP = "history"
N = 53511
TICKS = 41760
ROOT = wire.d.ROOT
PLAN = ROOT / "research/catch-renew-firstfleet-stream-plan.ko.md"


def pins():
    return {
        str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest()
        for p in (
            Path(__file__).resolve(),
            Path(feed.__file__).resolve(),
            PLAN,
            Path(wire.__file__).resolve(),
        )
    }


def edits():
    trace = wire.frozen()
    need(sha256(wire.TRACE.read_bytes()).hexdigest() == trace["sha256"])
    tick = 0
    rows = []
    with wire.TRACE.open("rb") as src:
        for raw in src:
            if b"\tP\t" not in raw:
                continue
            t, k, slot, x, _ = raw.split()
            need(k == b"P")
            t = int(t)
            index = (t + 299) // 300
            need(tick <= index <= TICKS)
            if index == TICKS:
                break
            while tick < index:
                yield tick, rows
                rows = []
                tick += 1
            rows.append([t, int(slot), int(x) or None])
    while tick < TICKS:
        yield tick, rows
        rows = []
        tick += 1


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def do_GET(self):
        raw = self.server.pages.get(self.path)
        self.send_response_only(404 if raw is None else 200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw or b"")))
        self.end_headers()
        if raw is not None:
            self.wfile.write(raw)


def uri(t, kind, g):
    return f"/{SHOP}/{t}/{kind}/{g}"


def trial(server, path):
    primary = feed.Mirror(SHOP, N)
    reference = {i: (0, None) for i in range(1, N + 1)}
    count = Counter()
    windows = Counter()
    problems = Counter()
    histogram = Counter()
    buffer = {}
    victim = None

    def get(t, kind, g, cost=count):
        req = f"GET {uri(t, kind, g)} HTTP/1.0\r\nHost: offerwatch.invalid\r\n\r\n".encode()
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(5)
            sock.connect(str(path))
            sock.sendall(req)
            res = b""
            while data := sock.recv(16384):
                res += data
                need(len(res) < 16384)
        head, raw = res.split(b"\r\n\r\n", 1)
        cost.update(gets=1, sent=len(req), received=len(res), body=len(raw))
        if head.startswith(b"HTTP/1.0 404 "):
            raise FileNotFoundError
        need(
            head
            == f"HTTP/1.0 200 OK\r\nContent-Type: application/json\r\nContent-Length: {len(raw)}".encode()
        )
        return raw

    def snapshot():
        return [[at, i, value] for i, (at, value) in reference.items()]

    def upload(t, k, rows):
        parts = feed.pages(SHOP, N, t, k, rows)
        server.pages.update({uri(t, k, i): page for i, page in enumerate(parts)})
        return len(parts)

    def recover(t, k, g):
        return get(t, k, g, problems)

    for tick, updates in edits():
        if tick >= 8:
            for g in range(buffer.pop(tick - 8)):
                del server.pages[uri(tick - 8, "delta" if tick > 8 else "full", g)]
        kind = "delta" if tick else "full"
        if tick and victim is None and len(updates) > 100:
            victim = tick
            mirror = feed.Mirror(SHOP, N)
            mirror.latest = primary.latest.copy()
            mirror.tick = tick - 1
        for t, k, value in updates:
            reference[k] = (t, value)
        rows = updates if tick else snapshot()
        buffer[tick] = upload(tick, kind, rows)
        start = count["gets"]
        received = primary.sync(tick, kind, get)
        need(
            received == rows
            and count["gets"] - start == max(1, (len(rows) + 99) // 100)
        )
        if tick == victim:
            key = uri(tick, kind, 1)
            tmp = server.pages.pop(key)
            old = mirror.latest.copy()
            try:
                mirror.sync(tick, kind, recover)
                raise ValueError("Missing page accepted")
            except FileNotFoundError:
                need(mirror.tick == tick - 1 and mirror.latest == old)
                problems["blocked"] = 1
            server.pages[key] = tmp
            mirror.sync(tick, kind, recover)
            need(mirror.latest == reference)
            problems["retryGET"] = problems["gets"]
        if victim is not None and tick == victim + 8:
            before = problems["gets"]
            for t in range(victim + 1, tick + 1):
                mirror.sync(t, "delta", recover)
            need(mirror.latest == reference)
            problems["shortGET"] = problems["gets"] - before
        if victim is not None and tick == victim + 17:
            before = problems["gets"]
            try:
                mirror.sync(victim + 9, "delta", recover)
                raise ValueError("Old page retained")
            except FileNotFoundError:
                need(mirror.tick == victim + 8)
            upload(tick, "full", snapshot())
            mirror.sync(tick, "full", recover)
            need(mirror.latest == reference)
            problems["longGET"] = problems["gets"] - before
        windows.update(
            ticks=1,
            rows=len(rows),
            unknown=sum(r[2] is None for r in rows),
            versions=len(updates),
        )
        if tick:
            windows["repeated"] += len(rows) - len({r[1] for r in rows})
            windows["empty"] += int(not rows)
            histogram[str(buffer[tick])] += 1
        if tick % 1000 == 0:
            need(reference == primary.latest)
    need(
        reference == primary.latest
        and primary.tick == TICKS - 1
        and problems["longGET"] == 537
    )
    return {
        "pins": pins(),
        "wire": wire.frozen()["sha256"],
        "main": count,
        "recovery": problems,
        "editions": windows,
        "histogram": histogram,
        "matched": len(reference),
    }


def measure():
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "changes.sock"
        with socketserver.UnixStreamServer(str(p), Handler) as server:
            server.pages = {}
            runner = threading.Thread(
                target=server.serve_forever, args=(0.05,), daemon=True
            )
            runner.start()
            try:
                return trial(server, p)
            finally:
                server.shutdown()
                runner.join()


if __name__ == "__main__":
    print(json.dumps(measure(), indent=2))
