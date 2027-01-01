"""Run actual Woo Store API handlers behind loopback NGINX via a restricted local adapter."""

import http.client
import socket
import subprocess
import tempfile
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_catch_echo as echo

from . import catch_fare_shop as shop
from . import lantern_catchup_cache as cache

lab, need, exact, w = shop.lab, shop.need, shop.exact, shop.w
ROOT = shop.ROOT
PLAN = ROOT / "research/catch-echo-plan.ko.md"
PHP = Path(__file__).with_name("catch_echo.php")
HELPER = ROOT / "tools/offerwatch_catch_echo.php"
HOST = cache.HOST
STORE = "woo-lab"
HASH = "89e04e5220b6ad65d8dbea5ff438ed12ab0117ae9a97d612f10e0d87540f4d24"


def worker():
    raw = shop.replace(
        shop.worker(), b"'tune','farecookie'", b"'echo','tune','farecookie'"
    )
    return shop.replace(
        raw,
        b"$data = ow_fare_run($op);",
        b"require $lab.'/echo.php'; $data = ow_echo_run($op);",
    )


class Store(shop.Store):
    def __init__(self, site, stack):
        lab.shop.woo._check(site)
        for name, source in (("echo.php", PHP), ("echo-helper.php", HELPER)):
            with (site.root / name).open("xb") as f:
                f.write(source.read_bytes())
        super().__init__(site, stack)

    def allow(self, ids):
        super().allow(ids)
        self.approved = ids.copy()
        self.relative = echo.path(ids)
        (self.lab / "current.query").write_bytes(
            self.relative.partition("?")[2].encode()
        )

    def origin(self, check, *, legacy=False, private=False):
        p = self.lab / "echo-in.json"
        p.write_text(w.encode({"check": check, "legacy": legacy, "private": private}))
        meta = self._call("echo")
        body = self.lab / "echo-out.json"
        raw = body.read_bytes()
        body.unlink()
        need(meta["bytes"] == len(raw) <= 131072)
        return meta, raw


@contextmanager
def store(cls=Store):
    raw = worker()
    with (
        patch.object(lab, "worker", lambda: raw),
        patch.object(lab, "Store", cls),
        lab.store() as site,
    ):
        yield site


def config(front, back):
    raw = cache.config(front, back, ("bypass",))
    return (
        raw.replace("location /bypass/", "location = /wp-json/wc/store/v1/products")
        .replace(
            "proxy_cache_bypass $http_cache_control;",
            "proxy_cache_bypass $http_x_lab_origin;",
        )
        .replace("proxy_no_cache 1;", "proxy_no_cache $http_x_lab_origin;")
    )


def sources():
    return {
        "base": shop.pins(),
        "files": [
            shop.batch.prev.trial.digest(p)
            for p in (PLAN, PHP, HELPER, __file__, echo.__file__, cache.__file__)
        ],
        "worker": lab.digest(worker()),
        "setup": lab.digest(config(1, 2).encode()),
        "binary": HASH,
    }


class Origin(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        server = self.server
        if (
            self.path != server.shop.relative
            or self.headers.get("Authorization")
            or self.headers.get("Cookie")
        ):
            self.send_error(404)
            return
        value = self.headers.get(echo.HEADER)
        if value != server.expected:
            self.send_error(400)
            return
        while_legacy = server.legacy
        meta, raw = server.shop.origin(value, legacy=while_legacy)
        server.calls.append(meta)
        self.send_response(200)
        self.send_header(
            "Cache-Control",
            "public, max-age=30" if while_legacy else meta["cache"] or "no-store",
        )
        if meta["outgoing"]:
            self.send_header("Last-Modified", meta["outgoing"])
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


class Proxy:
    def __init__(self, server, port):
        self.server = server
        self.port = port
        self.log = []

    def get(self, route, relative, headers, deadline):
        start = lab.now()
        s = self.server
        need(
            relative == s.shop.relative
            and route in ("prime", "regular", "origin", "direct")
        )
        s.legacy = route == "prime"
        s.expected = headers.get(echo.HEADER)
        n = len(s.calls)
        outgoing = headers.copy()
        if route == "origin":
            outgoing["X-Lab-Origin"] = "1"
        port = s.server_port if route == "direct" else self.port
        need(start < deadline)
        conn = http.client.HTTPConnection(
            HOST, port, timeout=min(2, (deadline - start) / 1000)
        )
        try:
            conn.request("GET", relative, headers=outgoing)
            response = conn.getresponse()
            raw = response.read(131073)
            need(response.status == 200 and len(raw) <= 131072)
            out = echo.Response(
                STORE,
                relative,
                response.status,
                response.getheader("Cache-Control"),
                response.getheader("Age"),
                raw,
            )
            data = {
                "route": route,
                "headers": headers,
                "status": out.status,
                "age": out.age,
                "cache": out.cache_control,
                "state": response.getheader("X-Cache", "DIRECT"),
                "last_modified": response.getheader("Last-Modified"),
                "origin": s.calls[n:],
                "raw": raw.decode(),
                "start": start,
                "end": lab.now(),
            }
            self.log.append(data)
            return out
        finally:
            conn.close()

    def route(self, name):
        return lambda *args: self.get(name, *args)


@contextmanager
def proxy(site, binary):
    binary = Path(binary).resolve(strict=True)
    need(lab.digest(binary.read_bytes()) == HASH)
    version = subprocess.run(
        [binary, "-v"], capture_output=True, text=True, check=True, timeout=3
    )
    need(version.stderr.strip() == cache.VERSION)
    with (
        tempfile.TemporaryDirectory(prefix="ow-echo-") as tmp,
        HTTPServer((HOST, 0), Origin) as server,
    ):
        server.shop = site
        server.expected = None
        server.calls = []
        server.legacy = False
        with socket.socket() as sock:
            sock.bind((HOST, 0))
            port = sock.getsockname()[1]
        Path(tmp, "lab.conf").write_text(config(port, server.server_port))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        proc = subprocess.Popen(
            [binary, "-p", tmp + "/", "-e", "stderr", "-c", "lab.conf"]
        )
        try:
            for _ in range(100):
                need(proc.poll() is None)
                try:
                    if cache.fetch(port, "/ready", {})[0] == 200:
                        break
                except OSError:
                    pass
                time.sleep(0.01)
            else:
                raise RuntimeError("Local proxy did not start")
            yield Proxy(server, port)
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
            server.shutdown()
            thread.join(timeout=2)
