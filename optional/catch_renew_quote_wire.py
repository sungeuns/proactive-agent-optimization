"""Local q1 quote experiment. The only backend is the disposable three-route PHP fixture."""

import gzip
import http.client
import json
import re
import secrets
import socket
from time import perf_counter_ns, time_ns

from . import catch_renew_cart_wire as cart

HOST, need = cart.HOST, cart.need
TYPE = "application/json"
HOLD = b'["q1","hold"]'
ITEMS = tuple(f"WX-{n}" for n in range(101, 109))
GUEST = cart.ADDRESS
FRESH = 10_000


def now():
    return time_ns() // 1_000_000


def encode(obj):
    return json.dumps(obj, allow_nan=False, separators=(",", ":")).encode("ascii")


def request(sku, nonce, deadline):
    return encode(["q1", sku, "KR", "63122", 1, nonce, deadline])


def parse(raw):
    need(type(raw) is bytes and 0 < len(raw) <= 256)
    doc = json.loads(raw)
    version, sku, country, postal, qty, nonce, deadline = doc
    need(encode(doc) == raw and type(doc) is list)
    need(version == "q1" and sku in ITEMS and (country, postal) == ("KR", "63122"))
    need(type(qty) is int and qty == 1 and type(deadline) is int and deadline > 0)
    need(type(nonce) is str and re.fullmatch("[0-9a-f]{24}", nonce))
    return sku, nonce, deadline


def validate(body, query, begin, end):
    sku, nonce, deadline = parse(query)
    need(type(body) is bytes and len(body) <= 256)
    doc = json.loads(body)
    need(type(doc) is list and encode(doc) == body)
    version, name, currency, unit, fee, total, accepted, observed, ref = doc
    need((version, name, currency, ref) == ("q1", sku, "KRW", nonce))
    need(accepted is True and all(type(n) is int for n in (unit, fee, total, observed)))
    need(unit > 0 and fee >= 0 and unit + fee == total < 10**11)
    need(begin <= observed <= end < deadline <= begin + FRESH)
    return [unit, fee, total]


class Verifier:
    """Each quote owns an empty token set. No cookies, account, coupons or external URL."""

    def __init__(self, ids, port, key):
        self.ids = {name: ids[name] for name in ITEMS}
        self.key, self.port = key, port
        self.used = set()
        self.seen = set()
        self.trace = []

    def call(self, route, headers, data=None):
        """Send a real Store API request and charge both full HTTP/1.1 messages."""
        need(route in cart.ROUTES and (data is None) == (route == "cart"))
        method = "GET" if data is None else "POST"
        payload = b"" if data is None else encode(data)
        fields = {
            "Host": f"{HOST}:{self.port}",
            "Connection": "close",
            "X-OW-Lab": self.key,
            "Accept-Encoding": "gzip",
            **headers,
        }
        if data is not None:
            fields.update({"Content-Type": TYPE, "Content-Length": str(len(payload))})
        need(all("\r" not in x and "\n" not in x for x in fields.values()))
        head = (
            f"{method} /wp-json/wc/store/v1/{route} HTTP/1.1\r\n"
            + "".join(f"{k}: {v}\r\n" for k, v in fields.items())
            + "\r\n"
        ).encode("ascii")
        raw = head + payload
        with socket.create_connection((HOST, self.port), timeout=15) as sock:
            sock.sendall(raw)
            with sock.makefile("rb") as stream:
                response = stream.read(cart.LIMIT)
        incoming, sep, compressed = response.partition(b"\r\n\r\n")
        self.trace.append(
            [len(head), len(payload), len(incoming) + len(sep), len(compressed)]
        )
        need(sep and len(response) < cart.LIMIT)
        with http.client.HTTPResponse(cart.quote_http.Memory(response)) as reply:
            reply.begin()
            need(reply.status == (201 if route == cart.ROUTES[-1] else 200))
            need(
                reply.getheader("Content-Encoding") == "gzip"
                and compressed == reply.read()
            )
            body = json.loads(gzip.decompress(compressed))
            need(not body["errors"] and not body["coupons"])
            for key in ("Nonce", "Cart-Token"):
                if reply.getheader(key):
                    headers[key] = reply.getheader(key)
            need(all(headers.get(k) for k in ("Cart-Token", "Nonce")))
            if route == cart.ROUTES[-1]:
                (item,) = body["items"]
                need(
                    item["backorders_allowed"] is False
                    and item["show_backorder_badge"] is False
                )
                need(item["prices"]["price"] == item["totals"]["line_total"])
                need(
                    item["quantity_limits"]["minimum"]
                    <= 1
                    <= item["quantity_limits"]["maximum"]
                )
                need(
                    body["needs_shipping"] is True
                    and body["has_calculated_shipping"] is True
                )
                for field in ("total_price", "total_shipping", "total_items"):
                    need(re.fullmatch("0|[1-9][0-9]{0,10}", body["totals"][field]))
                need(body["totals"]["total_items"] == item["totals"]["line_total"])
            return body, reply.status

    def quote(self, raw):
        self.trace = []
        try:
            sku, nonce, deadline = parse(raw)
            need(nonce not in self.used)
        except (ValueError, TypeError):
            return 400, HOLD
        if not 0 < deadline - now() <= FRESH:
            return 408, HOLD
        self.used.add(nonce)
        try:
            amounts, status = cart.Session.check(self, sku, self.ids[sku], self.seen)
            need(status == [200, 200, 201])
            stamp = now()
            if stamp >= deadline:
                return 408, HOLD
            return 200, encode(["q1", sku, "KRW", *amounts, True, stamp, nonce])
        except (
            ValueError,
            TypeError,
            KeyError,
            IndexError,
            OSError,
            http.client.HTTPException,
        ):
            return 502, HOLD


class Connection(cart.Session):
    """One fixed local POST over a persistent TCP/TLS socket pair. No public listener."""

    def __init__(self, stack, ctx, backend):
        super().__init__(stack, ctx, None, secrets.token_hex(24))
        self.backend = backend

    def header(self, size):
        return (
            f"POST /quote HTTP/1.1\r\nHost: {self.host}\r\n"
            f"X-OW-Lab: {self.key}\r\nContent-Type: {TYPE}\r\n"
            f"Cache-Control: no-store\r\nContent-Length: {size}\r\n\r\n"
        ).encode("ascii")

    def handle(self):
        # Only the fixed-size lab grammar is accepted. Read the request from TLS.
        lines = []
        for _ in range(7):
            line = self.reader.readline(256)
            need(line.endswith(b"\r\n"))
            lines.append(line)
            if line == b"\r\n":
                break
        size = int(lines[-2].removeprefix(b"Content-Length: "))
        need(0 < size <= 256 and b"".join(lines) == self.header(size))
        status, reply = self.backend.quote(self.reader.read(size))
        head = (
            f"HTTP/1.1 {status} {http.client.responses[status]}\r\n"
            f"Content-Type: {TYPE}\r\nCache-Control: no-store\r\n"
            f"Content-Length: {len(reply)}\r\n\r\n"
        ).encode("ascii")
        self.tls.write(head + reply)
        return len(head)

    def send(self, sku, *, expired=False):
        start = now()
        body = request(sku, secrets.token_hex(12), start + (-1 if expired else FRESH))
        header = self.header(len(body))
        before = self.stats.copy()
        tic = perf_counter_ns()
        self.client.sendall(header + body)
        head = self.handle()
        with http.client.HTTPResponse(self.client) as reply:
            reply.begin()
            need(reply.getheader("Cache-Control") == "no-store")
            need(
                reply.getheader("Content-Type") == TYPE and len(reply.getheaders()) == 3
            )
            raw = reply.read(257)
            need(len(raw) == int(reply.getheader("Content-Length")) <= 256)
            if reply.status == 200:
                amounts = validate(raw, body, start, now())
            else:
                need(reply.status in (400, 408, 502) and raw == HOLD)
                amounts = None
        us = (perf_counter_ns() - tic) // 1000
        meter = [
            len(header),
            len(body),
            head,
            len(raw),
            self.stats["rx"] - before["rx"],
            self.stats["tx"] - before["tx"],
        ]
        return reply.status, amounts, meter, us, self.backend.trace
