"""Disposable WooCommerce and serial, metered TLS 1.3 loopback cart requests."""

import gzip
import http.client
import io
import json
import secrets
import socket
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from unittest.mock import patch

from . import catch_renew_relay_wire as wire
from .woo import quote_http, runtime

HOST, need = wire.HOST, wire.need
ROUTES = ("cart", "cart/update-customer", "cart/add-item")
ADDRESS = {"country": "KR", "postcode": "63122", "state": "", "city": ""}
LIMIT = 1024**2


@contextmanager
def store():
    """The same isolated CLI fixture and restricted PHP router as turns_batch."""
    captured = []
    database = runtime.database

    @contextmanager
    def remember(dest, base, exe, env):
        with database(dest, base, exe, env) as secret:
            captured.append(
                (
                    dest,
                    env
                    | {
                        "OW_LAB": str(dest),
                        "OW_DB_PASS": secret,
                        "OW_SALT": secrets.token_hex(48),
                        "OW_LAB_KEY": secrets.token_hex(24),
                    },
                )
            )
            yield secret

    items = [
        {"sku": f"WX-{101 + i}", "regular": 120000, "price": 95000 - 100 * i}
        for i in range(8)
    ]
    with (
        patch.object(runtime, "database", remember),
        runtime.store(bytecode=True) as ask,
    ):
        ((dest, env),) = captured
        ids = ask("seed", items=items, cost=4000, threshold=96000)["ids"]
        env["OW_LAB_ITEM"] = str(ids["WX-101"])
        doc = dest / "http"
        doc.mkdir(mode=0o700)
        router = quote_http.quote_router(dest, runtime.HERE / "turns_batch.php")
        src = router.read_text()
        anchor = "if (PHP_SAPI !== 'cli-server'"
        need(src.count(anchor) == 1)
        router.write_text(
            src.replace(
                anchor,
                "$allowed=array_intersect($allowed,['cart','cart/update-customer','cart/add-item']);\n"
                + anchor,
            )
        )
        with socket.socket() as sock:
            sock.bind((HOST, 0))
            port = sock.getsockname()[1]
        php = runtime.binaries()[-1]
        cmd = [
            *php,
            "-d",
            "memory_limit=512M",
            "-d",
            "opcache.enable_cli=1",
            "-d",
            "display_errors=stderr",
            "-d",
            "sendmail_path=/bin/false",
            "-d",
            "allow_url_fopen=0",
            "-d",
            "date.timezone=UTC",
            "-S",
            f"{HOST}:{port}",
            "-t",
            str(doc),
            str(router),
        ]
        proc = subprocess.Popen(
            cmd,
            cwd=doc,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            for _ in range(80):
                need(proc.poll() is None)
                try:
                    with socket.create_connection((HOST, port), timeout=0.2):
                        break
                except ConnectionRefusedError:
                    time.sleep(0.025)
            else:
                raise RuntimeError("Loopback PHP startup failed")
            yield ask, ids, port, env["OW_LAB_KEY"], dest / "metrics"
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()


def forward(raw, port):
    """One internal cleartext hop. Reframe PHP close-delimited responses for TLS keep-alive."""
    request = raw.replace(b" HTTP/1.1\r\n", b" HTTP/1.1\r\nConnection: close\r\n", 1)
    with socket.create_connection((HOST, port), timeout=15) as upstream:
        upstream.sendall(request)
        with upstream.makefile("rb") as stream:
            response = stream.read(LIMIT)
    head, sep, payload = response.partition(b"\r\n\r\n")
    need(sep and len(response) < LIMIT and b"transfer-encoding:" not in head.lower())
    fields = [
        f
        for f in head.split(b"\r\n")
        if not f.lower().startswith((b"connection:", b"content-length:"))
    ]
    return b"\r\n".join(
        [*fields, f"Content-Length: {len(payload)}".encode(), b"", payload]
    )


class Session:
    """One active profile per case. Each new guest starts without tokens or cookies."""

    def count(self, name, n):
        self.stats[name] += n

    def __init__(self, stack, ctx, port, key):
        self.port, self.key = port, key
        self.context = ctx.server
        self.stats = {"rx": 0, "tx": 0}
        with socket.socket() as listener:
            listener.bind((HOST, 0))
            listener.listen(1)
            listener.settimeout(5)
            self.host = f"{HOST}:{listener.getsockname()[1]}"
            raw = stack.enter_context(
                socket.create_connection(listener.getsockname(), timeout=5)
            )
            sock, peer = listener.accept()
            stack.enter_context(sock)
            need(peer == raw.getsockname())
        for side in (sock, raw):
            side.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            side.settimeout(10)
        with ThreadPoolExecutor(1) as pool:
            opening = pool.submit(wire.lab._TLS, sock, self)
            self.client = stack.enter_context(
                ctx.client.wrap_socket(raw, server_hostname=HOST)
            )
            self.tls = opening.result(timeout=10)
        self.reader = io.BufferedReader(self.tls)
        need(self.client.version() == "TLSv1.3")
        self.hello = self.stats.copy()

    def call(self, route, headers, data=None):
        need(route in ROUTES and (data is None) == (route == "cart"))
        method = "GET" if data is None else "POST"
        payload = (
            b"" if data is None else json.dumps(data, separators=(",", ":")).encode()
        )
        fields = {
            "Host": self.host,
            "X-OW-Lab": self.key,
            "Accept-Encoding": "gzip",
            **headers,
        }
        if data is not None:
            fields.update(
                {
                    "Content-Type": "application/json",
                    "Content-Length": str(len(payload)),
                }
            )
        need(all("\r" not in x and "\n" not in x for x in fields.values()))
        head = (
            f"{method} /wp-json/wc/store/v1/{route} HTTP/1.1\r\n"
            + "".join(f"{k}: {v}\r\n" for k, v in fields.items())
            + "\r\n"
        )
        raw = head.encode("ascii") + payload
        before = self.stats.copy()
        self.client.sendall(raw)
        received = self.reader.read(len(raw))
        need(raw == received)
        answer = forward(received, self.port)
        need(len(answer) < 65536)
        self.tls.write(answer)
        result = bytearray()
        while len(result) < len(answer):
            block = self.client.recv(len(answer) - len(result))
            need(block)
            result.extend(block)
        need(result == answer)
        with http.client.HTTPResponse(quote_http.Memory(bytes(result))) as reply:
            reply.begin()
            if reply.status not in (200, 201):
                raise RuntimeError(f"Unexpected {route} HTTP status {reply.status}")
            need(reply.getheader("Content-Encoding") == "gzip")
            body = reply.read()
            decoded = json.loads(gzip.decompress(body))
            need(not decoded["errors"] and not decoded["coupons"])
            for k in ("Nonce", "Cart-Token"):
                if reply.getheader(k):
                    headers[k] = reply.getheader(k)
            need(all(headers.get(k) for k in ("Nonce", "Cart-Token")))
            return decoded, [
                reply.status,
                len(raw) - len(payload),
                len(payload),
                len(answer) - len(body),
                len(body),
                self.stats["rx"] - before["rx"],
                self.stats["tx"] - before["tx"],
            ]

    def check(self, sku, pid, seen):
        headers = {}
        empty, first = self.call(ROUTES[0], headers)
        need(empty["items"] == [] and headers["Cart-Token"] not in seen)
        seen.add(headers["Cart-Token"])
        customer, second = self.call(
            ROUTES[1],
            headers,
            {"billing_address": ADDRESS, "shipping_address": ADDRESS},
        )
        need(customer["items"] == [])
        cart, third = self.call(ROUTES[2], headers, {"id": pid, "quantity": 1})
        for state in (customer, cart):
            need(
                state["shipping_address"]["country"] == "KR"
                and state["shipping_address"]["postcode"] == "63122"
            )
        (item,) = cart["items"]
        totals = cart["totals"]
        (package,) = cart["shipping_rates"]
        (rate,) = [r for r in package["shipping_rates"] if r["selected"]]
        need(
            item["sku"] == sku
            and item["id"] == pid
            and item["quantity"] == cart["items_count"] == 1
        )
        need(
            cart["has_calculated_shipping"]
            and rate["price"] == totals["total_shipping"]
        )
        need(totals["currency_code"] == "KRW" and totals["currency_minor_unit"] == 0)
        need(
            totals["total_tax"]
            == totals["total_fees"]
            == totals["total_discount"]
            == "0"
        )
        unit = int(item["totals"]["line_total"])
        fee = int(totals["total_shipping"])
        need(unit + fee == int(totals["total_price"]))
        return [unit, fee, unit + fee], [first, second, third]
