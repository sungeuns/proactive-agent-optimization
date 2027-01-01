"""Small WebSub exercise on a fresh loopback socket. No arbitrary destinations."""

import hmac
import re
import secrets
import sqlite3
import time
from contextlib import closing, contextmanager
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Thread
from urllib.parse import parse_qsl, urlencode

from . import perks, resend, sub_page
from .sub_page import check

TYPE = "text/html; charset=utf-8"
FORM = "application/x-www-form-urlencoded"


def now():
    return time.time_ns() // 1000000


def params(s):
    pairs = parse_qsl(
        s,
        keep_blank_values=True,
        strict_parsing=True,
        max_num_fields=8,
        errors="strict",
    )
    check(len(pairs) == len(dict(pairs)))
    return dict(pairs)


def mac(secret, body):
    return "sha256=" + hmac.digest(secret.encode(), body, "sha256").hex()


class Receiver:
    """Store a public revision before acknowledging it. Local approvals live elsewhere."""

    def __init__(self, db, pair, channel):
        self.db = db
        self.pair = pair
        self.channel = channel
        self.secret = secrets.token_hex(24)
        self.pending = None
        self.until = 0
        self.closed = False
        self.wake = Event()
        self.events = []
        self.fail = False
        with closing(sqlite3.connect(self.db)) as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS public (id INTEGER PRIMARY KEY, snapshot TEXT NOT NULL)"
            )

    def read(self):
        with closing(sqlite3.connect(self.db)) as conn:
            row = conn.execute("SELECT snapshot FROM public WHERE id=1").fetchone()
            return resend.parse(row[0]) if row else None

    def remember(self, html):
        record = sub_page.read_page(html)
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            old = conn.execute("SELECT snapshot FROM public WHERE id=1").fetchone()
            if old:
                prior = resend.parse(old[0])
                if resend.choose([prior, record]) == prior:
                    return False
            conn.execute(
                "INSERT OR REPLACE INTO public VALUES(1,?)", (resend.render(*record),)
            )
        self.wake.set()
        return True

    def confirm(self, query):
        args = params(query)
        mode = args.get("hub.mode")
        if args.get("hub.topic") != self.pair["self"] or not self.pending:
            return 404, b""
        if mode == "denied" and self.pending == "subscribe":
            self.pending = None
            self.until = 0
            return 204, b""
        if mode != self.pending:
            return 404, b""
        token = args.get("hub.challenge", "")
        check(re.fullmatch("[+./=a-zA-Z0-9_-]{1,256}", token))
        if mode == "subscribe":
            seconds = args.get("hub.lease_seconds", "")
            check(re.fullmatch("[1-9][0-9]{0,6}", seconds))
            self.until = now() + 1000 * int(seconds)
        else:
            self.until = 0
            self.closed = True
        self.pending = None
        return 200, token.encode()

    def receive(self, headers, body):
        if self.closed or now() >= self.until:
            return 410
        if self.fail:
            self.fail = False
            return 503
        # Acknowledge an untrusted payload without scheduling work.
        if headers.get_all("X-Hub-Signature", []) != [headers.get("X-Hub-Signature")]:
            return 204
        sig = headers.get("X-Hub-Signature", "")
        if not sig.isascii() or not hmac.compare_digest(sig, mac(self.secret, body)):
            return 204
        check(headers.get_all("Content-Type") == [TYPE])
        self.remember(body.decode("ascii"))
        return 204


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(4)

    def respond(self, status, body=b"", extra=()):
        self.send_response(status)
        if status not in (204, 304):
            self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in extra:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        site = self.server.site
        path, _, query = self.path.partition("?")
        if path in site.callbacks:
            try:
                status, data = site.callbacks[path].confirm(query)
                self.respond(status, data, [("Content-Type", "text/plain")])
            except ValueError:
                self.respond(404)
            return
        if path not in site.routes or query:
            self.respond(404)
            return
        mode = site.routes[path]
        record = site.current
        tag = resend.tag(record)
        meta = [("ETag", tag), ("Cache-Control", "no-cache"), ("Content-Type", TYPE)]
        if mode == "header":
            meta.append(("Link", sub_page.headers(site.pair)))
        if self.headers.get("If-None-Match") == tag:
            self.respond(304, extra=meta)
            return
        page = sub_page.render(
            record, site.pair if mode == "embedded" else None, mode == "typed"
        )
        self.respond(200, page.encode(), meta)

    def do_POST(self):
        site = self.server.site
        try:
            check(
                not self.headers.get("Transfer-Encoding")
                and len(self.headers.get_all("Content-Length", [])) == 1
            )
            length = int(self.headers["Content-Length"])
            check(0 < length <= perks.LIMIT)
            body = self.rfile.read(length)
            check(len(body) == length)
            if self.path == site.hub:
                check(self.headers.get("Content-Type") == FORM)
                site.register(params(body.decode("ascii")))
                status = 202
            elif self.path in site.callbacks:
                status = site.callbacks[self.path].receive(self.headers, body)
            else:
                status = 404
            self.respond(status)
        except ValueError:
            self.respond(400)


class Lab:
    """The application never opens a connection to a caller-provided URL."""

    def __init__(self, addr, record):
        self.addr = addr
        self.base = f"http://127.0.0.1:{addr[1]}"
        prefix = "/" + secrets.token_hex(12)
        self.hub = prefix + "/hub"
        self.topic = prefix + "/public"
        self.pair = sub_page.links(
            self.base + self.topic, self.base + self.hub, lab=True
        )
        self.routes = {
            self.topic: "header",
            **{prefix + "/" + k: k for k in ("plain", "typed", "embedded", "header")},
        }
        self.current = record
        self.callbacks = {}
        self.pending = {}
        self.active = {}
        self.zero = now()

    def client(self, db):
        path = "/callback/" + secrets.token_hex(24)
        sub = Receiver(db, None, path)
        self.callbacks[path] = sub
        return sub

    def exchange(self, sub, action, path, body=None, headers=None):
        start = now() - self.zero
        with closing(HTTPConnection(*self.addr, timeout=4)) as client:
            client.request(
                "GET" if body is None else "POST",
                path,
                body=body,
                headers=headers or {},
            )
            res = client.getresponse()
            content = res.read(perks.LIMIT + 1)
            check(len(content) <= perks.LIMIT)
        sub.events.append(
            [
                action,
                start,
                now() - self.zero,
                res.status,
                len(body or b""),
                len(content),
            ]
        )
        return res.status, res.headers, content

    def discover(self, sub, mode):
        path = next(p for p, k in self.routes.items() if k == mode and p != self.topic)
        code, headers, content = self.exchange(sub, "discover_" + mode, path)
        check(code == 200)
        page = content.decode("ascii")
        if mode in ("embedded", "header"):
            pair = sub_page.discover(
                self.base + path,
                headers.get_all("Link", []),
                page,
                self.pair["hub"],
                lab=True,
            )
            check(pair == self.pair)
            sub.pair = pair
        sub.source = self.topic if mode in ("embedded", "header") else path
        sub.remember(page)
        return sub.read()

    def refresh(self, sub):
        previous = sub.read()
        status, headers, content = self.exchange(
            sub, "refresh", sub.source, headers={"If-None-Match": resend.tag(previous)}
        )
        if status == 304:
            check(headers["ETag"] == resend.tag(previous))
        else:
            check(status == 200)
            page = content.decode("ascii")
            check(resend.tag(sub_page.read_page(page)) == headers["ETag"])
            sub.remember(page)
        return sub.read()

    def register(self, args):
        channel = args.get("hub.callback", "").removeprefix(self.base)
        check(
            channel in self.callbacks
            and args.get("hub.callback") == self.base + channel
        )
        mode = args.get("hub.mode")
        check(
            mode in ("subscribe", "unsubscribe")
            and args.get("hub.topic") == self.pair["self"]
        )
        check(
            set(args)
            == {
                "hub.mode",
                "hub.topic",
                "hub.callback",
                "hub.secret",
                "hub.lease_seconds",
            }
        )
        check(args["hub.secret"] == self.callbacks[channel].secret)
        self.pending[channel] = args

    def request(self, sub, mode="subscribe"):
        check(not sub.pending and not sub.closed and sub.pair == self.pair)
        sub.pending = mode
        fields = {
            "hub.mode": mode,
            "hub.topic": sub.pair["self"],
            "hub.callback": self.base + sub.channel,
            "hub.secret": sub.secret,
            "hub.lease_seconds": "300",
        }
        result, _, _ = self.exchange(
            sub, mode, self.hub, urlencode(fields).encode(), {"Content-Type": FORM}
        )
        check(result == 202)

    def verify(self, sub, lease=300, deny=False):
        args = self.pending.pop(sub.channel)
        mode = "denied" if deny else args["hub.mode"]
        query = {"hub.topic": args["hub.topic"], "hub.mode": mode}
        if not deny:
            query["hub.challenge"] = secrets.token_urlsafe(20)
        if mode == "subscribe":
            query["hub.lease_seconds"] = str(lease)
        start = now()
        status, _, reply = self.exchange(
            sub, "verify_" + mode, sub.channel + "?" + urlencode(query)
        )
        if deny:
            check(status == 204)
        else:
            check(status == 200 and reply == query["hub.challenge"].encode())
        if mode == "subscribe":
            self.active[sub.channel] = (start + 1000 * lease, args["hub.secret"])
        else:
            self.active.pop(sub.channel, None)

    def deliver(self, sub, record=None, invalid=False):
        expiry, secret = self.active.get(sub.channel, (0, None))
        if now() >= expiry:
            return None
        body = sub_page.render(record or self.current).encode()
        signature = mac("not-the-key" if invalid else secret, body)
        fields = {
            "Content-Type": TYPE,
            "Link": sub_page.headers(self.pair),
            "X-Hub-Signature": signature,
        }
        return self.exchange(sub, "push", sub.channel, body, fields)[0]


@contextmanager
def lab(record):
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        server.request_queue_size = 32
        server.site = Lab(server.server_address, record)
        thread = Thread(
            target=server.serve_forever, kwargs={"poll_interval": 0.025}, daemon=True
        )
        thread.start()
        try:
            yield server.site
        finally:
            server.shutdown()
            thread.join()


def wait_update(site, sub, previous, *, backup_ms, cutoff_ms, after_refresh=None):
    """Wait for a newer public snapshot. At most one conditional GET inside this wait."""
    check(0 <= backup_ms < cutoff_ms <= 60000)
    start = now()
    for until in (backup_ms, cutoff_ms):
        while not sub.closed:
            sub.wake.clear()
            current = sub.read()
            check(previous[0] == current[0] and previous[2]["sku"] == current[2]["sku"])
            if now() - start >= cutoff_ms:
                return None
            if current[1] > previous[1]:
                return current
            remaining = start + until - now()
            if remaining <= 0:
                break
            sub.wake.wait(remaining / 1000)
        if sub.closed:
            return None
        if until == backup_ms:
            site.refresh(sub)
            if after_refresh:
                after_refresh()
    return None
