"""Loopback-only origin and wall-clock clients for the isolated shop lab."""

import hashlib
import json
import threading
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, HTTPServer

from tools import offerwatch_renew_bridge_origin as origin

from . import catch_renew_bridge_cases as plan
from .catch_renew_reprice_live import MS, NS, need, sleep_until


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        name = self.path[1:]
        need(name in ("current.html", "history.html", "current.json", "history.json"))
        start = NS()
        try:
            item = json.loads(self.server.file.read_bytes())
        except FileNotFoundError:
            item = None
        loaded = NS()
        if item and not item["sale"]:
            self.server.high = item
        if item and item["sale"] and self.server.scene == "stale_feed":
            item = self.server.high
        tag = ""
        body = b""
        if item is None or plan.block(
            self.server.scene, item["sale"], loaded // MS - item["time"]
        ):
            code = 503
        else:
            body = item[name].encode()
            tag = '"' + hashlib.sha256(body).hexdigest() + '"'
            code = 200
            if self.headers.get("If-None-Match") == tag:
                code = 304
                body = b""
        self.server.proof = (start, loaded)
        self.send_response_only(code)
        self.send_header(
            "Content-Type",
            "text/html; charset=utf-8"
            if name.endswith(".html")
            else "application/json",
        )
        self.send_header("Cache-Control", "no-cache")
        if tag:
            self.send_header("ETag", tag)
        if code != 304:
            self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body:
            self.wfile.write(body)


def launch(stack, file):
    host = stack.enter_context(HTTPServer(("127.0.0.1", 8081), Handler))
    host.file = file
    th = threading.Thread(target=host.serve_forever, daemon=True)
    th.start()
    stack.callback(th.join)
    stack.callback(host.shutdown)
    return host


def fetch(row):
    # This transport is fixed to the private namespace. No arbitrary URLs.
    _j, kind, fmt, tag = row
    name = plan.variant(kind, fmt)
    conn = HTTPConnection("127.0.0.1", 8081, timeout=3)
    try:
        at = NS()
        conn.request("GET", "/" + name, headers={"If-None-Match": tag} if tag else {})
        reply = conn.getresponse()
        body = reply.read(4097)
        done = NS()
        code = reply.status
        etag = reply.getheader("ETag", "")
        need(
            (
                code == 200
                and body
                and tag != etag
                and etag == '"' + hashlib.sha256(body).hexdigest() + '"'
            )
            or (
                not body
                and (code == 304 and tag == etag and tag or code == 503 and not etag)
            )
        )
        return at, done, code, etag, body
    finally:
        conn.close()


def public(data, received, size):
    return data | {"arm": "get", "http": 200, "received": received, "size": size}


def poll(host, mail, repeat, first, stop):
    reads = []
    tags = {}
    j = 0
    while j < 150:
        sleep_until(first + j * plan.FAST * MS)
        if stop.is_set():
            return reads
        for kind, fmt in plan.tick(j, repeat):
            tag = tags.get((kind, fmt), "")
            at, done, code, etag, body = fetch((j, kind, fmt, tag))
            lo, hi = host.proof
            reads.append([j, kind, fmt, at, lo, hi, done, code, len(body), tag, etag])
            if code == 200:
                p = public(origin.parse(body, fmt), done // MS, len(body))
                tags[kind, fmt] = etag
                mail.emit("get", len(reads) - 1, p, kind, fmt)
        j += 1
    raise RuntimeError("Poll stop missing")
