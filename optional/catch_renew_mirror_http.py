"""A wall-clock loopback-only seller and an offline byte-for-byte audit."""

import json
import socket
import socketserver
import threading
import time
from contextlib import contextmanager
from hashlib import sha256
from itertools import product

from . import catch_renew_pool_http as wire

FORMATS = wire.FORMATS
METHODS = ("rotate", "batch", "full", "changes", "journal")
SKU = wire.SKU
STEP_MS = 250
NS = time.time_ns
MS = 10**6
STEP = STEP_MS * MS
LANES = tuple(product(METHODS, FORMATS))
BATCH = "prices.{}?sku=" + ",".join(SKU)
require = wire.require


def initial():
    return wire.frames(
        [(0, {"sku": k, "price": 100000, "until": 0, "available": True}) for k in SKU]
    )


def advance(history, sku, price, until, at):
    _, rev, prices, revisions = history[-1]
    require(sku in SKU and type(price) is type(until) is int and price > 0)
    require(
        rev == 1
        and until == 0
        or rev == 2
        and revisions[sku] == 2
        and price == 100000
        and until > 0
    )
    current = prices[sku] | {"price": price, "until": until}
    return [
        *history,
        (at, rev + 1, prices | {sku: current}, revisions | {sku: rev + 1}),
    ]


def journal(pages, fmt):
    if fmt == "json":
        return b"[" + b",".join(pages) + b"]"
    content = b"".join(
        b"<section>" + p[len(wire.HEAD.encode()) : -7] + b"</section>" for p in pages
    )
    return wire.HEAD.encode() + content + b"</html>"


def split(body, fmt):
    if fmt == "json":
        pages = [wire.dump(p) for p in json.loads(body)]
    else:
        data = body[
            len(wire.HEAD.encode()) + len(b"<section>") : -len(b"</section></html>")
        ]
        pages = [
            wire.HEAD.encode() + p + b"</html>"
            for p in data.split(b"</section><section>")
        ]
    require(pages and body == journal(pages, fmt))
    return pages


def response(history, blackout_ms, loaded, request):
    _, rev, _, revisions = history[-1]
    if blackout_ms and (
        rev == 2 or rev == 3 and loaded < history[-1][0] + blackout_ms * MS
    ):
        return wire.reply(503)
    path = request.split(b" ")[1][1:].decode("ascii")
    page, _, query = path.partition("?")
    name, fmt = page.split(".")
    require(fmt in FORMATS)
    if path == BATCH.format(fmt):
        request = request.replace(path.encode(), page.encode(), 1)
    elif name == "journal":
        since = int(query.removeprefix("since="))
        require(0 <= since <= rev)
        if since == rev:
            return wire.reply(204)
        pages = []
        for _, r, items, last in history[since:]:
            changed = [items[k] for k in SKU if last[k] == r]
            pages.append(wire.render(r - 1, r, changed, fmt))
        return wire.reply(200, fmt, journal(pages, fmt))
    elif name in SKU:
        since = int(query.removeprefix("since="))
        require(0 < since <= revisions[name])
        if since == revisions[name]:
            return wire.reply(204)
    return wire.respond(history[-1], False, request)


def order(tick, reverse):
    i = (tick + 1) % len(LANES)
    sequence = LANES[i:] + LANES[:i]
    return sequence[::-1] if reverse else sequence


class Reader:
    def __init__(self, method, fmt):
        self.method = method
        self.fmt = fmt
        self.current = {}
        self.tag = None
        self.versions = {}

    def packet(self, key):
        fmt = self.fmt
        cursor = self.current.get("revision", 0)
        if self.method == "batch":
            path = BATCH.format(fmt)
        elif self.method == "journal":
            path = f"journal.{fmt}?since={cursor}"
        elif self.method == "changes":
            path = f"prices.{fmt}?since={cursor}"
        elif self.method == "rotate" and key:
            path = f"{key}.{fmt}?since={self.versions[key]}"
        else:
            path = f"prices.{fmt}"
        header = f"If-None-Match: {self.tag}\r\n" if self.tag else ""
        return f"GET /{path} HTTP/1.1\r\nHost: demo\r\n{header}\r\n".encode("ascii")

    def decode(self, key, raw):
        head, body = raw.split(b"\r\n\r\n", 1)
        code = int(head.split()[1])
        if code != 200:
            require(not body and code in (204, 304, 503))
            return code, 0, []
        if self.method in ("batch", "full"):
            self.tag = '"' + sha256(body).hexdigest() + '"'
            require(f"ETag: {self.tag}\r\n".encode() in head)
        snapshots = []
        pages = split(body, self.fmt) if self.method == "journal" else [body]
        for page in pages:
            if self.method == "rotate" and key:
                data = wire.merge({"revision": self.versions[key]}, page, self.fmt, key)
                require(data["revision"] > self.current["revision"])
                self.versions[key] = data["revision"]
                items = self.current["products"].copy()
                items[SKU.index(key)] = data["products"][0]
                self.current = data | {"products": items}
            else:
                self.current = wire.merge(self.current, page, self.fmt)
                if self.method == "rotate":
                    self.versions = dict.fromkeys(SKU, self.current["revision"])
            snapshots.append(self.current)
        return code, len(body), snapshots


class Handler(socketserver.StreamRequestHandler):
    disable_nagle_algorithm = True

    def handle(self):
        host = self.server
        while line := self.rfile.readline(512):
            packet = line
            while (line := self.rfile.readline(512)) != b"\r\n":
                require(line and len(packet) < 1024)
                packet += line
            packet += line
            with host.lock:
                host.loaded = NS()
                history = host.history
            raw = response(history, host.blackout, host.loaded, packet)
            host.digest.update(packet + raw)
            self.wfile.write(raw)


class Host(socketserver.TCPServer):
    def publish(self, sku, price, until):
        with self.lock:
            lo = NS()
            updated = advance(self.history, sku, price, until, lo)
            hi = NS()
            self.history = updated[:-1] + [(hi, *updated[-1][1:])]
        return [lo, hi]

    def start(self, first_ns, offset, reverse, blackout_ms, emit):
        require(not self.worker and len(self.history) == 1 and blackout_ms >= 0)
        self.first, self.offset, self.reverse, self.blackout, self.emit = (
            first_ns,
            offset,
            reverse,
            blackout_ms,
            emit,
        )
        self.readers = {k: Reader(*k) for k in LANES}
        self.client = sha256()
        self.reads = []
        self.poll(-1)
        require(NS() < first_ns)
        self.worker = threading.Thread(target=self.loop, daemon=True)
        self.worker.start()

    def poll(self, tick):
        key = SKU[(tick + self.offset) % len(SKU)] if tick >= 0 else None
        for method, fmt in order(tick, self.reverse):
            r = self.readers[method, fmt]
            packet = r.packet(key)
            started = NS()
            self.sock.sendall(packet)
            raw = wire.receive(self.reader)
            received = NS()
            code, size, snapshots = r.decode(key, raw)
            ready = NS()
            self.client.update(packet + raw)
            self.reads.append(
                [
                    started,
                    self.loaded,
                    received,
                    ready,
                    code,
                    len(packet),
                    len(raw),
                    size,
                ]
            )
            if snapshots:
                self.emit(method, fmt, ready, snapshots)

    def loop(self):
        try:
            tick = 0
            while True:
                due = self.first + tick * STEP
                self.halt.wait(max(0, (due - NS()) / 1e9))
                if self.halt.is_set() and due >= self.stopped:
                    return
                if NS() >= due:
                    self.poll(tick)
                    tick += 1
        except Exception as exc:  # noqa: BLE001 - re-raised on the caller thread by stop()
            self.error = exc

    def stop(self):
        require(self.worker and not self.halt.is_set())
        self.stopped = NS()
        self.halt.set()
        self.worker.join()
        if self.error:
            raise self.error
        require(self.digest.digest() == self.client.digest())
        return {
            "reads": self.reads,
            "stopped": self.stopped,
            "sha256": self.digest.hexdigest(),
        }


@contextmanager
def origin():
    with Host(("127.0.0.1", 0), Handler) as host:
        host.history = initial()
        host.lock = threading.Lock()
        host.halt = threading.Event()
        host.worker = host.error = None
        host.digest = sha256()
        with (
            socket.create_connection(host.server_address, timeout=5) as sock,
            sock.makefile("rb") as reader,
        ):
            host.sock, host.reader = sock, reader
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            service = threading.Thread(target=host.handle_request, daemon=True)
            service.start()
            try:
                yield host
            finally:
                if host.worker and not host.halt.is_set():
                    host.stop()
        service.join()


def audit(
    receipt, sku, high, until, rise, sale, first_ns, offset, reverse, blackout_ms, emit
):
    """Regenerate both HTTP directions and replay only events the client could decode."""
    stopped = receipt["stopped"]
    require(
        0 < rise[0] <= rise[1] <= sale[0] <= sale[1] <= stopped and first_ns < stopped
    )
    require(type(blackout_ms) is int and blackout_ms >= 0)
    history = advance(initial(), sku, high, 0, rise[1])
    history = advance(history, sku, 100000, until, sale[1])
    count = (stopped - first_ns + STEP - 1) // STEP
    reads = receipt["reads"]
    require(len(reads) == (count + 1) * len(LANES))
    readers = {k: Reader(*k) for k in LANES}
    stats = {k: {"gets": 0, "wire": 0, "body": 0, "errors": 0} for k in LANES}
    digest = sha256()
    prev = i = 0
    for tick in range(-1, count):
        key = SKU[(tick + offset) % len(SKU)] if tick >= 0 else None
        for method, fmt in order(tick, reverse):
            row = reads[i]
            i += 1
            require(len(row) == 8 and all(type(x) is int for x in row))
            started, loaded, received, ready = row[:4]
            require(0 < started <= loaded <= received <= ready and prev <= started)
            require(
                ready < min(first_ns, rise[0])
                if tick < 0
                else first_ns + tick * STEP <= started
            )
            require(not any(lo < loaded < hi for lo, hi in (rise, sale)))
            prev = ready
            r = readers[method, fmt]
            req = r.packet(key)
            current = history[: 1 + int(loaded >= rise[1]) + int(loaded >= sale[1])]
            raw = response(current, blackout_ms, loaded, req)
            digest.update(req + raw)
            code, size, snapshots = r.decode(key, raw)
            require(row[4:] == [code, len(req), len(raw), size])
            out = stats[method, fmt]
            out["gets"] += 1
            out["wire"] += len(req) + len(raw)
            out["body"] += size
            out["errors"] += int(code == 503)
            if snapshots:
                emit(method, fmt, ready, snapshots)
    require(digest.hexdigest() == receipt["sha256"])
    return stats
