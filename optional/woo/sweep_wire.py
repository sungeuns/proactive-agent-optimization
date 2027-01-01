"""Local paired HTTP/1.1 readers for frozen public store snapshots. No user data."""

import gzip
import hashlib
import io
import json
import re
import socket
import threading
import time
from contextlib import contextmanager
from email.utils import formatdate
from http.client import parse_headers
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from tools import woo_list
from tools.woo_delta import restore

from .blind import ms
from .prices import require
from .reader import Price

KEYS = ("item", "item_data", "grid", "grid_data", "api", "clock", "stable", "unlimited")
SKUS = [f"OW-{i:03}" for i in range(99)] + ["UTC"]
MARKET = "lab-kr"


def slim(doc):
    woo_list.unpack(doc)
    return {k: doc[k] for k in ("market", "currency", "items")}


def render(source, typed):
    pieces = ['<!doctype html><html lang="ko"><meta charset="utf-8"><body>']
    for row in source:
        require(row["type"] == "simple" and row["stock"], "Unexpected inventory")
        pieces.append(
            "<article><h2>" + row["sku"] + "</h2>" + row["html"] + "<em>재고 있음</em>"
        )
        if typed:
            pieces.append(
                '<script type="application/ld+json">'
                + woo_list.encode(row["schema"])
                + "</script>"
            )
        pieces.append("</article>")
    return "".join(pieces) + "</body></html>"


def read_html(text, typed, ids):
    sections = text.split("<article>")
    require(
        len(sections) == len(ids) + 1
        and sections[0]
        == '<!doctype html><html lang="ko"><meta charset="utf-8"><body>',
        "Incomplete document",
    )
    rows = []
    for (ident, sku), part in zip(ids, sections[1:], strict=True):
        require(
            part.startswith("<h2>" + sku + "</h2>")
            and part.count("<em>재고 있음</em>") == 1,
            "Unknown item",
        )
        parser = Price()
        parser.feed(part)
        parser.close()
        (price,) = parser.bdi
        require(
            re.fullmatch(r"[1-9][0-9]{0,2}(?:,[0-9]{3})*₩", price)
            and len(parser.blocks) == int(typed),
            "Bad price copy",
        )
        value = int(price[:-1].replace(",", ""))
        if typed:
            schema = json.loads(parser.blocks[0])
            (proposal,) = schema["offers"]
            require(
                schema["sku"] == sku
                and proposal["@type"] == "Offer"
                and proposal["priceCurrency"] == "KRW"
                and proposal["price"] == str(value)
                and proposal["availability"] == "https://schema.org/InStock",
                "Conflicting information",
            )
            value = int(proposal["price"])
        rows.append([ident, sku, value, 1])
    return rows


def tag(body):
    return '"' + hashlib.sha256(body).hexdigest() + '"'


def response(content, html=False):
    packed = gzip.compress(content.encode("utf8"), compresslevel=6, mtime=0)
    return tag(packed), packed, "text/html" if html else "application/json"


def pages(source, api, doc):
    require(
        len(source) == 100 and [p["sku"] for p in source] == SKUS, "Wrong public scope"
    )
    paths = {
        "/api": response(woo_list.encode(api)),
        "/clock": response(woo_list.encode(doc)),
        "/stable": response(woo_list.encode(slim(doc))),
    }
    for suffix in ("", "_data"):
        paths["/grid" + suffix] = response(render(source, bool(suffix)), True)
        for i, product in enumerate(source):
            paths[f"/item{suffix}/{i:02}"] = response(
                render([product], bool(suffix)), True
            )
    return doc["observed"], doc["until"], paths


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True

    def log_message(self, *args):
        pass

    def do_GET(self):
        observed, until, paths = self.server.edition
        if (
            self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}"
            or self.headers.get("Accept-Encoding") != "gzip"
            or self.path not in paths
            or "Authorization" in self.headers
            or "Cookie" in self.headers
        ):
            self.send_error(400)
            return
        token, body, content_type = paths[self.path]
        match = self.headers.get("If-None-Match") == token
        self.send_response_only(304 if match else 200)
        self.send_header("Date", formatdate(usegmt=True))
        self.send_header("Cache-Control", "no-cache")
        self.send_header("ETag", token)
        self.send_header("X-Observed", str(observed))
        self.send_header("X-Until", str(until))
        if not match:
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if not match:
            self.wfile.write(body)


@contextmanager
def origin():
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as host:
        thread = threading.Thread(target=host.serve_forever, daemon=True)
        thread.start()
        try:
            yield host
        finally:
            host.shutdown()
            thread.join()


def parse(path, content, pairs, obs, until):
    if path.startswith(("/grid", "/item")):
        items = read_html(content, "_data" in path, pairs)
    elif path == "/api":
        items = woo_list.build([json.loads(content)], MARKET, obs, until)["items"]
    else:
        doc = json.loads(content)
        if path == "/stable":
            require(
                set(doc) == {"items", "market", "currency"}, "Unknown public fields"
            )
            doc.update(format=woo_list.FORMAT, observed=obs, until=until)
        require(
            doc["observed"] == obs and doc["until"] == until,
            "Snapshot lifetime mismatch",
        )
        items = restore(None, doc, MARKET, obs, 30)["items"]
    require([(r[0], r[1]) for r in items] == pairs, "Wrong page or SKU")
    return items


class Link:
    """Raw lines count actual octets, including request target and CRLFs."""

    def __init__(self, stack, port):
        self.port = port
        self.sock = stack.enter_context(
            socket.create_connection(("127.0.0.1", port), timeout=5)
        )
        self.stream = stack.enter_context(self.sock.makefile("rb"))
        self.cache = {}

    def read(self, path, pairs):
        base = self.cache.get(path)
        lines = [
            f"GET {path} HTTP/1.1",
            f"Host: 127.0.0.1:{self.port}",
            "Accept-Encoding: gzip",
        ]
        if base:
            lines.append("If-None-Match: " + base[0])
        request = ("\r\n".join(lines) + "\r\n\r\n").encode("ascii")
        self.sock.sendall(request)
        status = self.stream.readline(1024)
        headers = bytearray()
        for _ in range(24):
            line = self.stream.readline(1024)
            headers.extend(line)
            if line == b"\r\n":
                break
        else:
            raise ValueError("Missing header boundary")
        h = parse_headers(io.BytesIO(headers))
        require(
            len({k.lower() for k in h}) == len(h) and h["Cache-Control"] == "no-cache",
            "Unexpected cache headers",
        )
        obs, until, token = int(h["X-Observed"]), int(h["X-Until"]), h["ETag"]
        require(0 < obs < until and (base is None or obs >= base[2]), "Clock reversal")
        code = int(status.split()[1])
        size = 0
        if code == 304:
            require(base and token == base[0] and "Content-Length" not in h, "Bad 304")
            items = base[1]
        else:
            require(code == 200 and h["Content-Encoding"] == "gzip", "Bad response")
            size = int(h["Content-Length"])
            require(0 < size <= 512000, "Unexpected payload length")
            body = self.stream.read(size)
            require(len(body) == size and token == tag(body), "Wrong body")
            items = parse(path, gzip.decompress(body).decode(), pairs, obs, until)
        require([(i, s) for i, s, _, _ in items] == pairs, "Mismatched cache")
        self.cache[path] = token, items, obs
        current = int(time.time())
        return items if obs <= current < min(until, obs + 2) else [], [
            code,
            len(request),
            len(status) + len(headers),
            size,
        ]


def indices(key, offset, step):
    if key.startswith("item"):
        return [(offset + 10 * step + i) % 100 for i in range(10)]
    return list(range(100))


def scan(link, key, pairs, offset, step):
    start = ms()
    slots = indices(key, offset, step)
    if key.startswith("item") or key == "unlimited":
        page = "item" if key == "unlimited" else key
        jobs = [(f"/{page}/{i:02}", [pairs[i]]) for i in slots]
    else:
        jobs = [("/" + key, pairs)]
    rows, counts = [], []
    for path, expected in jobs:
        found, record = link.read(path, expected)
        rows.extend(found)
        counts.append(record)
    good = [sku for _, sku, price, state in rows if state and price <= 110000]
    return {
        "from": start,
        "to": ms(),
        "got": len(rows),
        "candidates": good,
        "http": counts,
    }
