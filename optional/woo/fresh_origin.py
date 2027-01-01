"""Loopback-only paired seller policies for a WooCommerce rendering."""

import hashlib
import json
import subprocess
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .fresh_buyer import KEYS
from .probe import ROOT

HEADERS = ("public, max-age=120", "no-store", "no-cache", "no-cache")
POLICY = ("reuse", "no_store", "bytes", "edited")


def policy(key):
    return POLICY[KEYS.index(key) // 2]


def format_of(key):
    return ("html", "markup")[KEYS.index(key) % 2]


def tag(key, raw, modified):
    if policy(key) == "bytes":
        return '"' + hashlib.sha256(raw).hexdigest() + '"'
    if policy(key) == "edited":
        return f'"edited-{modified}"'
    return None


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}":
            self.send_error(400)
            return
        if self.path == "/":
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", "0")
            self.send_header(
                "Content-Security-Policy", "default-src 'none'; connect-src 'self'"
            )
            self.end_headers()
            return
        key = self.path[1:]
        if len(key) != 1 or key not in KEYS or not self.server.snapshot:
            self.send_error(404)
            return
        source = self.server.snapshot
        raw = source[format_of(key)].encode()
        validator = tag(key, raw, source["modified"])
        prior = self.headers.get("If-None-Match")
        code = 304 if validator and validator == prior else 200
        self.server.log.append([key, code, prior, len(raw) if code == 200 else 0])
        self.send_response(code)
        self.send_header("Cache-Control", HEADERS[KEYS.index(key) // 2])
        if validator:
            self.send_header("ETag", validator)
        if code == 200:
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        if code == 200:
            self.wfile.write(raw)


@contextmanager
def process(args):
    child = subprocess.Popen(
        args, cwd=ROOT, text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE
    )
    try:
        yield child
    finally:
        child.stdin.close()
        try:
            if child.wait(timeout=10):
                raise RuntimeError("Local reader exited with error")
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()
            raise
        finally:
            child.stdout.close()


def rpc(child, data):
    child.stdin.write(json.dumps(data) + "\n")
    child.stdin.flush()
    return json.loads(child.stdout.readline())


@contextmanager
def browser():
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as origin:
        origin.snapshot, origin.log = None, []
        thread = threading.Thread(target=origin.serve_forever, daemon=True)
        thread.start()
        try:
            with process(
                ["node", "optional/fresh_chrome.cjs", str(origin.server_port)]
            ) as child:
                version = json.loads(child.stdout.readline())["ready"]

                def read(snapshot, i):
                    origin.snapshot = snapshot
                    origin.log = []
                    keys = KEYS[i % 8 :] + KEYS[: i % 8]
                    results = rpc(child, {"keys": list(keys)})
                    if sorted(results) != list(KEYS) or any(
                        item["status"] != 200 for item in results.values()
                    ):
                        raise ValueError("Browser group was incomplete")
                    return results, sorted(origin.log)

                yield version, read
        finally:
            origin.shutdown()
            thread.join()
