"""Loopback TLS to a real PHP server and WP REST front controller in a disposable store."""

import http.client
import io
import json
import re
import secrets
import subprocess
import tempfile
import threading
import time
import zipfile
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

from tools import packing as p
from tools import packing_kit as kit
from tools import packing_wire as wire
from tools.sale_times import require

from . import packing_fields as field
from .woo import runtime

c = p.c
HOST = "offerwatch.invalid"
CATALOG = c.API + "products?" + field.QUERY
WITH_HTML = c.API + "products?" + field.seller.base.QUERY
ADD = p.sprint.CART + "/add-item"
ROUTES = {
    ("GET", CATALOG): "list",
    ("GET", WITH_HTML): "markup",
    ("GET", p.sprint.CART): "cart",
    ("POST", wire.UPDATE): "address",
    ("POST", ADD): "add",
}


@contextmanager
def merchant(mode):
    """One database per merchant. No routes to Woo administration, files or checkout."""
    require(mode in ("off", "packing", "select"))
    db = runtime.database
    private = {}

    @contextmanager
    def capture(dest, base, exe, env):
        with db(dest, base, exe, env) as password:
            private.update(dest=dest, env=env | {"OW_DB_PASS": password})
            try:
                yield password
            finally:
                private.clear()

    with (
        patch.object(runtime, "database", capture),
        field.seller.store(publish=False) as (cart, change, _, assign),
    ):
        root = private["dest"]
        require(root.parent == Path("/tmp") and root.name.startswith("ow-wc-"))
        body = kit.package()
        with zipfile.ZipFile(io.BytesIO(body)) as z:
            for part in ("next", "sprint", "packing", "select"):
                z.extract(f"offerwatch-{part}/offerwatch-{part}.php", root / "trial")
        public = root / "empty"
        public.mkdir()
        auth = secrets.token_hex(32)
        env = private["env"] | {
            "OW_LOCAL_KEY": auth,
            "OW_LAB": str(root),
            "OW_SALT": secrets.token_hex(48),
            "OW_EXPERIMENT": mode,
        }
        php = runtime.binaries()[2]
        for setting in (
            "display_errors=0",
            "log_errors=1",
            "sendmail_path=/bin/false",
            "allow_url_fopen=0",
            "date.timezone=UTC",
            "memory_limit=512M",
        ):
            php += ["-d", setting]
        cmd = [
            *php,
            "-S",
            "127.0.0.1:0",
            "-t",
            public,
            Path(__file__).with_name("select_server.php"),
        ]
        with (
            (root / "server.log").open("w+b") as log,
            subprocess.Popen(
                cmd,
                env=env,
                cwd=root,
                stdout=subprocess.DEVNULL,
                stderr=log,
                stdin=subprocess.DEVNULL,
            ) as proc,
        ):
            try:
                for _ in range(100):
                    line = (root / "server.log").read_bytes()[:512]
                    match = re.search(rb"127\.0\.0\.1:(\d+)\)", line)
                    if match or proc.poll() is not None:
                        break
                    time.sleep(0.02)
                require(match and proc.poll() is None)
                port = int(match[1])
                require(1024 <= port <= 65535)

                def withhold():
                    (root / "withheld").touch(mode=0o600, exist_ok=False)

                yield cart, change, assign, (port, auth), withhold
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(3)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait()


def response(endpoint, method, path, headers, body):
    port, auth = endpoint
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=4)
    try:
        conn.request(method, path, body=body, headers=headers | {"X-Ow-Local": auth})
        with conn.getresponse() as resp:
            raw = resp.read(c.LIMIT + 1)
            require(0 < len(raw) <= c.LIMIT)
            return resp.status, resp.getheaders(), raw
    finally:
        conn.close()


class Audit:
    """The relay never stores token, address, challenge, cart contents or raw headers on disk."""

    def __init__(self):
        self.rows = []
        self.seen = set()
        self.saved = {}
        self.fault = None
        self.change = None
        self.failed = False

    def relay(self, endpoint, method, path, headers, body):
        kind = ROUTES[(method, path)]
        selected = headers.get(wire.PACKING)
        if selected:
            require(
                re.fullmatch("[a-f0-9]{32}", selected) and selected not in self.seen
            )
            self.seen.add(selected)
        if kind == "cart" and "Cart-Token" in headers:
            kind = "confirm"
        sent = dict(headers.items())
        fault = self.fault
        if fault == "drop-" + kind:
            del sent[wire.PACKING]
        if fault == "replay-" + kind:
            # A deliberately broken cache returns the last real panel from another synthetic grant.
            require(selected and kind in self.saved)
            status, fields, raw = self.saved[kind]
        else:
            status, fields, raw = response(endpoint, method, path, sent, body)
            if selected and fault is None:
                self.saved[kind] = status, fields, raw
        if fault == "age-" + kind:
            fields = fields + [("Age", "12")]
        if fault == "strip-" + kind:
            fields = [(k, v) for k, v in fields if k.lower() != "vary"]
        if self.change is not None and kind == "add":
            fn, self.change = self.change, None
            fn()
        return kind, status, fields, raw


@contextmanager
def relay(endpoint):
    with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
        folder = Path(tmp)
        ctx, _ = field.lab.lab.tls(folder)
        audit = Audit()

        class Proxy(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass

            def do_GET(self):
                try:
                    self.forward()
                except Exception:
                    audit.failed = True
                    self.close_connection = True
                    raise

            do_POST = do_GET

            def forward(self):
                h = self.headers
                require(
                    h.get_all("Host") == [HOST] and (self.command, self.path) in ROUTES
                )
                require(
                    all(
                        k.lower()
                        in {
                            "host",
                            "accept-encoding",
                            "cache-control",
                            "accept",
                            "content-length",
                            "cart-token",
                            "content-type",
                            "x-offerwatch-check",
                            "x-offerwatch-packing",
                        }
                        and len(h.get_all(k)) == 1
                        for k in h
                    )
                )
                size = int(h.get("Content-Length", "0"))
                require(0 <= size <= 1024 and bool(size) == (self.command == "POST"))
                payload = self.rfile.read(size) if size else None
                # Python's client writes these single-line fields with exactly one space.
                sent = (
                    len(self.raw_requestline)
                    + 2
                    + sum(len(k) + len(v) + 4 for k, v in h.items())
                    + size
                )
                kind, status, fields, raw = audit.relay(
                    endpoint, self.command, self.path, h, payload
                )
                values = http.client.HTTPMessage()
                self.send_response_only(status)
                for k, v in fields:
                    if k.lower() not in (
                        "connection",
                        "transfer-encoding",
                        "content-length",
                    ):
                        self.send_header(k, v)
                        values[k] = v
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Connection", "close")
                received = 2 + sum(map(len, self._headers_buffer))
                nonce = h.get(wire.PACKING)
                echo = values.get_all(wire.PACKING, [])
                decoded = json.loads(raw)
                rows = decoded if type(decoded) is list else [decoded]
                panels = sum(p.FIELD in row.get("extensions", {}) for row in rows)
                record = {
                    "route": kind,
                    "status": status,
                    "request": sent,
                    "headers": received,
                    "body": len(raw),
                    "opt": bool(nonce),
                    "panel": panels,
                    "echo": "absent"
                    if not echo
                    else "ok"
                    if echo == [nonce]
                    else "other",
                    "rates": bool(h.get(wire.CHECK))
                    and values.get_all(wire.RATES) == [h[wire.CHECK]],
                    "vary": any(
                        wire.PACKING.lower() in s.lower().split(", ")
                        for s in values.get_all("Vary", [])
                    ),
                    "private": all(
                        k in values.get("Cache-Control", "").lower().split(", ")
                        for k in ("private", "no-store")
                    ),
                    "age": values.get("Age", "0"),
                    "quote": [
                        decoded["items"][0]["id"],
                        int(decoded["totals"]["total_price"]),
                    ]
                    if kind in ("add", "confirm")
                    else None,
                    "time": c.millis(),
                }
                audit.rows.append(record)
                self.end_headers()
                self.wfile.write(raw)
                self.close_connection = True

        with HTTPServer(("127.0.0.1", 0), Proxy) as server:
            server.socket = ctx.wrap_socket(server.socket, server_side=True)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                yield [str(server.server_port), str(folder / "cert.pem")] * 2, audit
            finally:
                audit.saved.clear()
                server.shutdown()
                thread.join(5)
                require(not thread.is_alive())
