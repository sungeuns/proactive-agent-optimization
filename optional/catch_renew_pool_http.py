"""Small isolated HTTP/1.1 price origin and deterministic one-connection replay."""

import json
import re
import socket
import socketserver
import sys
import threading
from hashlib import sha256
from itertools import product

FORMATS = ("html", "json")
ROUTES = ("direct", "sku", "full", "changes", "fast")
SCENARIOS = ("clean", "outage")
INTERVAL = 500
FAST = 50
DURATION = 10_000
N = 100
LIMIT = 2
SKU = tuple(f"RP-{n:02}" for n in range(1, 13))
HEAD = '<!doctype html><html lang="ko"><meta charset="utf-8"><title>매장 demo</title><h1>매장 demo</h1>'
LINE = "<p>{sku} · {price}원 · 마감 {until}ms · {status}</p>"
ITEM = re.compile(r"<p>(RP-\d\d) · (\d+)원 · 마감 (\d+)ms · (판매 가능|품절)</p>")
MARK = re.compile(r"<p>기준 (\d+) · 순번 (\d+)</p>")


def require(ok):
    if not ok:
        raise ValueError("Invalid price exchange")


def dump(x):
    return json.dumps(x, separators=(",", ":"), ensure_ascii=False).encode()


def render(base, rev, items, fmt):
    if fmt == "json":
        return dump({"shop": "demo", "base": base, "revision": rev, "products": items})
    require(fmt == "html")
    rows = "".join(
        LINE.format(**p, status="판매 가능" if p["available"] else "품절")
        for p in items
    )
    return (HEAD + f"<p>기준 {base} · 순번 {rev}</p>" + rows + "</html>").encode()


def parse(raw, fmt):
    if fmt == "json":
        x = json.loads(raw)
        base, rev, items = x["base"], x["revision"], x["products"]
    else:
        doc = raw.decode()
        mark = MARK.search(doc)
        require(mark)
        base, rev = map(int, mark.groups())
        items = [
            {"sku": k, "price": int(p), "until": int(u), "available": s == "판매 가능"}
            for k, p, u, s in ITEM.findall(doc)
        ]
    require(type(base) is type(rev) is int and 0 <= base < rev)
    require(type(items) is list and 0 < len(items) <= len(SKU))
    for p in items:
        require(type(p) is dict and set(p) == {"sku", "price", "until", "available"})
        require(p["sku"] in SKU and type(p["available"]) is bool)
        require(
            type(p["price"]) is type(p["until"]) is int and p["price"] > 0 <= p["until"]
        )
    names = [p["sku"] for p in items]
    require(names == sorted(set(names)) and raw == render(base, rev, items, fmt))
    return base, rev, items


def merge(current, raw, fmt, sku=None):
    """Reject partial snapshots and deltas for a different public base."""
    base, rev, items = parse(raw, fmt)
    require(rev > current.get("revision", 0))
    if base:
        require(not sku and base == current.get("revision") and rev - base <= LIMIT)
        prices = {p["sku"]: p for p in current["products"]}
        prices.update({p["sku"]: p for p in items})
        items = list(prices.values())
    require(tuple(p["sku"] for p in items) == ((sku,) if sku else SKU))
    return {"shop": "demo", "revision": rev, "products": items}


def blocked(scene, at):
    return scene == "outage" and (1500 <= at < 2000 or 4500 <= at < 5000)


def frames(events):
    """Publish changes atomically, coalescing same-time product events."""
    by_time = {}
    for time, p in events:
        by_time.setdefault(time, {})[p["sku"]] = p
    prices, revisions, timeline = {}, {}, []
    for rev, (at, changed) in enumerate(sorted(by_time.items()), 1):
        prices.update(changed)
        revisions.update(dict.fromkeys(changed, rev))
        timeline.append((at, rev, prices.copy(), revisions.copy()))
    return timeline


def request(fmt, route, key, tag, rev):
    if route in ("changes", "fast"):
        url = f"/prices.{fmt}?since={rev}"
    else:
        url = f"/{key}.{fmt}"
    header = f"If-None-Match: {tag}\r\n" if tag else ""
    return f"GET {url} HTTP/1.1\r\nHost: demo\r\n{header}\r\n".encode()


def reply(code, fmt="", body=b"", etag=""):
    phrase = {
        200: "OK",
        204: "No Content",
        304: "Not Modified",
        503: "Service Unavailable",
    }[code]
    head = f"HTTP/1.1 {code} {phrase}\r\n"
    if code == 200:
        mime = "text/html; charset=utf-8" if fmt == "html" else "application/json"
        head += f"Content-Type: {mime}\r\n"
    if code in (200, 503):
        head += f"Content-Length: {len(body)}\r\n"
    if etag:
        head += f"ETag: {etag}\r\n"
    return (head + "Cache-Control: private, no-cache\r\n\r\n").encode() + body


def respond(frame, outage, packet):
    if outage:
        return reply(503)
    _, revision, prices, revisions = frame
    path = packet.split(b" ")[1][1:].decode()
    name, suffix = path.split(".")
    fmt, _, cursor = suffix.partition("?since=")
    base = 0
    if name in SKU:
        items = [prices[name]]
        revision = revisions[name]
    else:
        require(name == "prices")
        if cursor:
            since = int(cursor)
            require(0 <= since <= revision)
            if since == revision:
                return reply(204)
            if revision - since <= LIMIT:
                base = since
        items = [prices[k] for k in SKU if revisions[k] > base]
    raw = render(base, revision, items, fmt)
    if cursor:
        return reply(200, fmt, raw)
    tag = '"' + sha256(raw).hexdigest() + '"'
    if f"\r\nIf-None-Match: {tag}\r\n".encode() in packet:
        return reply(304, etag=tag)
    return reply(200, fmt, raw, tag)


class Origin(socketserver.StreamRequestHandler):
    disable_nagle_algorithm = True

    def handle(self):
        while line := self.rfile.readline(512):
            packet = line
            while (line := self.rfile.readline(512)) != b"\r\n":
                require(line and len(packet) < 1024)
                packet += line
            packet += line
            raw = respond(*self.server.tick, packet)
            self.server.digest.update(packet + raw)
            self.wfile.write(raw)


def receive(src):
    headers, size = [], 0
    while True:
        line = src.readline(512)
        require(line.endswith(b"\r\n"))
        headers.append(line)
        if line == b"\r\n":
            break
        if line.startswith(b"Content-Length:"):
            size = int(line.split()[1])
    return b"".join(headers) + src.read(size)


def run(events, scene, fmt, route, channel=None, account=None):
    times = frames(events)
    step = FAST if route == "fast" else INTERVAL
    repeats = N if route == "direct" else 1
    keys = SKU if route in ("direct", "sku") else ("prices",)
    codes = dict.fromkeys(("200", "204", "304", "503"), 0)
    digest, cache, tags = sha256(), {}, {}
    total = wire = fallback = 0
    ledger = []
    for at in range(0, DURATION, step):
        current = next(x for x in reversed(times) if x[0] <= at)
        tick = current, blocked(scene, at)
        if channel:
            server, sock, reader = channel
            server.tick = tick
        batch = []
        for key in keys:
            before = cache.get(key, {})
            rev = before.get("revision", 0)
            req = request(fmt, route, key, tags.get(key), rev)
            if channel:
                # Separate GETs for every watcher. Equality verified before grouping.
                for n in range(repeats):
                    sock.sendall(req)
                    raw = receive(reader)
                    if n == 0:
                        response = raw
                    require(raw == response)
            else:
                response = respond(*tick, req)
            digest.update((req + response) * repeats)
            head, body = response.split(b"\r\n\r\n", 1)
            code = head.split()[1].decode()
            codes[code] += repeats
            wire += (len(req) + len(response)) * repeats
            total += len(body) * repeats
            if code == "200":
                entry = merge(before, body, fmt, key if key in SKU else None)
                cache[key] = entry
                if route in ("changes", "fast"):
                    fallback += int(rev > 0 and parse(body, fmt)[0] == 0)
                else:
                    tags[key] = head.split(b"ETag: ")[1].split(b"\r\n")[0].decode()
                if account:
                    account(at, key, entry)
            batch.append([int(code), len(body), cache.get(key, {}).get("revision", 0)])
        ledger.append(batch)
    if channel:
        require(server.digest.hexdigest() == digest.hexdigest())
    return {
        "scenario": scene,
        "format": fmt,
        "route": route,
        "codes": codes,
        "gets": sum(codes.values()),
        "bodyBytes": total,
        "wireBytes": wire,
        "fullFallbacks": fallback,
        "sha256": digest.hexdigest(),
        "polls": ledger,
    }


def live(data):
    rows = []
    with socketserver.TCPServer(("127.0.0.1", 0), Origin) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with (
                socket.create_connection(server.server_address, timeout=5) as sock,
                sock.makefile("rb") as reader,
            ):
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                order = list(product(SCENARIOS, FORMATS, ROUTES))
                for mode, events in data.items():
                    for args in order if mode == "first" else reversed(order):
                        server.digest = sha256()
                        rows.append(
                            dict(
                                mode=mode,
                                **run(events, *args, channel=(server, sock, reader)),
                            )
                        )
        finally:
            server.shutdown()
            thread.join()
    return rows


if __name__ == "__main__":
    sys.stdout.buffer.write(dump(live(json.load(sys.stdin))))
