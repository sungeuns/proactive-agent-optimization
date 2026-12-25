"""Bounded, loopback-only HTTP lab for an MCP Events webhook profile."""

import base64
import hmac
import json
import secrets
import sqlite3
import threading
import time
from collections import Counter
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .core import (
    EVENT,
    LEASE,
    MERCHANT,
    Agent,
    Merchant,
    check_event,
    check_offer,
    encode,
    identifier,
    integer,
    require,
    signing_key,
    token,
)

MAX_BODY = 16384
UNAVAILABLE = (TimeoutError, OSError, HTTPException, sqlite3.OperationalError)


def schema(properties):
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


CODE = {"type": "string", "pattern": "^[A-Za-z0-9_.-]{1,64}$"}
CATALOG = {
    "name": EVENT,
    "description": "An offer version changed. Verify current terms.",
    "delivery": ["webhook"],
    "inputSchema": schema({"sku": CODE, "grant": CODE}),
    "payloadSchema": schema(
        {
            "merchant": {"const": MERCHANT},
            "sku": CODE,
            "version": {"type": "integer", "minimum": 1},
        }
    ),
}


def unique_fields(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs), "duplicate field")
    return result


def signature(secret, msg_id, timestamp, body):
    content = f"{msg_id}.{timestamp}.".encode() + body
    digest = hmac.digest(signing_key(secret), content, "sha256")
    return "v1," + base64.b64encode(digest).decode()


def signed(secret, sid, msg_id, now, body):
    return {
        "webhook-id": msg_id,
        "webhook-timestamp": str(now),
        "webhook-signature": signature(secret, msg_id, now, body),
        "X-MCP-Subscription-Id": sid,
    }


def _request(server, method, path, body=b"", headers=None):
    # Never dereference a URL supplied by either side of the protocol.
    conn = HTTPConnection("127.0.0.1", server.server_port, timeout=3)
    try:
        conn.request(
            method, path, body, {"Content-Type": "application/json", **(headers or {})}
        )
        result = conn.getresponse()
        data = result.read(MAX_BODY + 1)
        require(len(data) <= MAX_BODY)
        return result.status, json.loads(data) if data else {}
    finally:
        conn.close()


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(4)

    def log_message(self, *args):
        pass

    def handle_request(self):
        try:
            require(self.headers.get("Host") == f"127.0.0.1:{self.server.server_port}")
            require(
                "Origin" not in self.headers and "Transfer-Encoding" not in self.headers
            )
            length = self.headers.get_all("Content-Length", ["0"])
            require(
                len(length) == 1 and length[0].isdigit() and int(length[0]) <= MAX_BODY
            )
            if self.command == "POST":
                require(self.headers.get_content_type() == "application/json")
            raw = self.rfile.read(int(length[0]))
            require(len(raw) == int(length[0]))
            msg = json.loads(raw, object_pairs_hook=unique_fields) if raw else {}
            require(isinstance(msg, dict))
            status, obj = self.server.route(
                self.command, self.path, self.headers, msg, raw
            )
        except PermissionError:
            status, obj = 403, {"error": "forbidden"}
        except KeyError:
            status, obj = 404, {"error": "unknown resource"}
        except (ValueError, TypeError, RecursionError, OverflowError):
            status, obj = 400, {"error": "invalid request"}
        except UNAVAILABLE:
            status, obj = 503, {"error": "temporarily unavailable"}
        data = encode(obj) if obj is not None else b""
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    do_GET = handle_request
    do_POST = handle_request


def bearer(key):
    return {"Authorization": "Bearer " + key}


def authorize(headers, key):
    if not hmac.compare_digest(
        headers.get("Authorization", "").encode(), bearer(key)["Authorization"].encode()
    ):
        raise PermissionError


class Lab:
    """One trusted test operator and one merchant. No production endpoints."""

    def __init__(self, folder, clock=None, auto=True, ports=(0, 0)):
        self.clock = clock or (lambda: int(time.time()))
        root = Path(folder)
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.agent = Agent(root / "agent.sqlite", self.clock)
        self.shop = Merchant(root / "shop.sqlite", self.clock)
        self.user_key, self.admin = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        self.counts = Counter()
        self.auto = auto
        self.wake = threading.Event()
        self.stop = threading.Event()
        self.flush_lock = threading.Lock()
        # This local guard cannot give distributed merchants atomic visibility.
        self.publication = threading.Lock()
        self.tasks = []
        self.store = ThreadingHTTPServer(("127.0.0.1", ports[0]), Handler)
        try:
            with self.agent.transaction() as db:
                saved = db.execute(
                    "SELECT port FROM endpoint WHERE singleton=1"
                ).fetchone()
                if saved:
                    require(
                        ports[1] in (0, saved[0]),
                        "callback cannot change during recovery",
                    )
                port = saved[0] if saved else ports[1]
                self.receiver = ThreadingHTTPServer(("127.0.0.1", port), Handler)
                db.execute(
                    "INSERT OR IGNORE INTO endpoint VALUES(1,?)",
                    (self.receiver.server_port,),
                )
        except Exception:
            if hasattr(self, "receiver"):
                self.receiver.server_close()
            self.store.server_close()
            raise
        self.store.route = self.merchant_route
        self.receiver.route = self.agent_route
        self.callback = f"http://127.0.0.1:{self.receiver.server_port}/events"

    def __enter__(self):
        for server in [self.receiver, self.store]:
            self.launch(lambda s=server: s.serve_forever(poll_interval=0.02))
        if self.auto:
            self.launch(self.worker)
        return self

    def launch(self, fn):
        thread = threading.Thread(target=fn, daemon=True)
        self.tasks.append(thread)
        thread.start()

    def __exit__(self, *args):
        self.stop.set()
        self.wake.set()
        if self.auto:
            self.tasks[-1].join(6)
        for server in [self.store, self.receiver]:
            server.shutdown()
            server.server_close()
        for thread in self.tasks:
            thread.join(2)

    def merchant_route(self, method, path, headers, msg, raw):
        if method == "GET" and path.startswith("/offers/"):
            sku = path[len("/offers/") :]
            require(token(sku))
            self.counts["offer_reads"] += 1
            return 200, self.shop.read(sku)
        if method == "POST" and path == "/publish":
            authorize(headers, self.admin)
            with self.publication:
                count = self.shop.change(msg)
            self.wake.set()
            return 200, {"queued": count}
        if method != "POST" or path != "/mcp":
            return 404, {}
        authorize(headers, self.user_key)
        require(msg.get("jsonrpc") == "2.0" and isinstance(msg.get("method"), str))
        if msg["method"] == "notifications/initialized":
            return 202, None
        rid = msg.get("id")
        require(type(rid) in (int, str))
        reply = {"jsonrpc": "2.0", "id": rid}
        try:
            reply["result"] = self.rpc_method(msg["method"], msg.get("params", {}))
        except (ValueError, TypeError, KeyError):
            reply["error"] = {"code": -32602, "message": "Invalid params"}
        except NotImplementedError:
            reply["error"] = {"code": -32601, "message": "Unknown method"}
        except ConnectionError:
            reply["error"] = {
                "code": -32015,
                "message": "CallbackEndpointError",
                "data": {"reason": "challenge_failed"},
            }
        return 200, reply

    def rpc_method(self, method, params):
        require(type(params) is dict)
        if method == "initialize":
            return {
                "protocolVersion": "2025-03-26",
                "capabilities": {"events": {}, "tools": {}},
                "serverInfo": {"name": "pao-local", "version": "0.2.0"},
            }
        if method == "tools/list":
            return {"tools": []}
        if method == "events/list":
            return {"events": [CATALOG]}
        if method not in ("events/subscribe", "events/unsubscribe"):
            raise NotImplementedError
        require(params["name"] == EVENT and params.get("cursor") is None)
        args, dest = params["arguments"], params["delivery"]
        require(type(args) is dict and set(args) == {"grant", "sku"})
        require(
            type(dest) is dict
            and dest["mode"] == "webhook"
            and dest["url"] == self.callback
        )
        sku, grant = args["sku"], args["grant"]
        require(token(sku) and token(grant))
        sid = identifier(grant, sku, self.callback)
        if method == "events/unsubscribe":
            self.shop.cancel(sid)
            return {}
        secret = dest["secret"]
        signing_key(secret)
        ttl_ms = params.get("ttlMs")
        require(ttl_ms is None or integer(ttl_ms, 1000))
        ttl = LEASE if ttl_ms is None else min(LEASE, ttl_ms // 1000)
        challenge = secrets.token_urlsafe(24)
        body = encode({"type": "verification", "challenge": challenge})
        auth = signed(
            secret, sid, "verify_" + secrets.token_hex(12), self.clock(), body
        )
        status, answer = self.post_hint(body, auth)
        echo = answer.get("challenge")
        if (
            status != 200
            or type(echo) is not str
            or not hmac.compare_digest(echo, challenge)
        ):
            raise ConnectionError("verification")
        return self.shop.register(sid, sku, secret, ttl)

    def post_hint(self, body, headers):
        return _request(self.receiver, "POST", "/events", body, headers)

    def agent_route(self, method, path, headers, msg, raw):
        if method != "POST" or path != "/events":
            return 404, {}
        for name in (
            "X-MCP-Subscription-Id",
            "webhook-id",
            "webhook-signature",
            "webhook-timestamp",
        ):
            require(len(headers.get_all(name, [])) == 1)
        sid, eid = headers["X-MCP-Subscription-Id"], headers["webhook-id"]
        stamp = headers["webhook-timestamp"]
        require(token(sid) and token(eid) and stamp.isdigit() and len(stamp) <= 12)
        w = self.agent.watch(sid)
        expected = signature(w["secret"], eid, stamp, raw)
        if abs(self.clock() - int(stamp)) > 60 or not hmac.compare_digest(
            expected.encode(), headers["webhook-signature"].encode()
        ):
            raise PermissionError
        if msg.get("type") == "verification":
            require(set(msg) == {"type", "challenge"} and token(msg["challenge"]))
            require(w["state"] in ("pending", "active") and self.clock() < w["expires"])
            self.counts["verified"] += 1
            return 200, {"challenge": msg["challenge"]}
        require(eid == msg.get("eventId"))
        return self.consider(sid, msg)

    def consider(self, sid, msg):
        """After transport authentication, resolve sid from a trusted local mapping."""
        w = self.agent.watch(sid)
        data = check_event(msg, self.clock())
        require(data["sku"] == w["sku"])
        eid = msg["eventId"]
        if w["state"] == "pending":
            return 503, {}
        if w["state"] == "complete" and self.clock() < w["expires"]:
            return 200, {}
        if w["state"] != "active" or self.clock() >= w["expires"]:
            return 410, {}
        if data["version"] <= w["version"] or self.agent.seen(sid, eid):
            return 200, {}
        with self.publication:
            snapshot = self.snapshot(w["sku"])
            decision = self.agent.decide(sid, snapshot, data["version"], eid)
        if decision == "behind":
            return 503, {}
        return 200, {}

    def snapshot(self, sku):
        require(token(sku))
        status, obj = _request(self.store, "GET", "/offers/" + sku)
        if status != 200:
            raise ConnectionError("snapshot unavailable")
        require(check_offer(obj)["sku"] == sku)
        return obj

    def rpc(self, method, params=None):
        query = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
        status, result = _request(
            self.store, "POST", "/mcp", encode(query), bearer(self.user_key)
        )
        require(status == 200 and "result" in result, "RPC failed")
        return result["result"]

    def params(self, sid, subscribe=True):
        w = self.agent.watch(sid)
        params = {
            "name": EVENT,
            "arguments": {"grant": w["grant_id"], "sku": w["sku"]},
            "delivery": {"mode": "webhook", "url": self.callback},
        }
        if subscribe:
            params["delivery"]["secret"] = w["secret"]
            params["ttlMs"] = (w["expires"] - self.clock()) * 1000
        return params

    def watch(self, sku="Q", *, approved=False, ceiling=700000, kind="price", ttl=3600):
        require(approved is True and integer(ttl) and ttl <= LEASE)
        baseline = self.snapshot(sku)
        require(baseline["currency"] == "KRW", "demo requires a KRW offer")
        sid = self.agent.propose(
            baseline,
            self.callback,
            approved=approved,
            ceiling=ceiling,
            kind=kind,
            expires=self.clock() + ttl,
        )
        try:
            result = self.rpc("events/subscribe", self.params(sid))
            require(result["id"] == sid)
            with self.publication:
                self.agent.decide(
                    sid,
                    self.snapshot(sku),
                    baseline["version"],
                    "reconcile",
                    activate=True,
                )
            return sid
        except Exception:
            self.agent.revoke(sid)
            try:
                self.rpc("events/unsubscribe", self.params(sid, False))
            except (OSError, HTTPException, sqlite3.OperationalError, ValueError):
                self.counts["cleanup_failures"] += 1
            raise

    def revoke(self, sid):
        self.agent.revoke(sid)
        self.rpc("events/unsubscribe", self.params(sid, False))

    def publish(self, offer):
        status, obj = _request(
            self.store, "POST", "/publish", encode(offer), bearer(self.admin)
        )
        require(status == 200, "publish rejected")
        return obj["queued"]

    def flush(self):
        with self.flush_lock:
            for item in self.shop.ready():
                body = item["body"].encode()
                headers = signed(
                    item["secret"], item["sub"], item["event_id"], self.clock(), body
                )
                self.counts["attempts"] += 1
                try:
                    status, _ = self.post_hint(body, headers)
                except UNAVAILABLE:
                    status = 0
                self.shop.finish_attempt(item, status)
                if status == 410:
                    self.shop.cancel(item["sub"])

    def worker(self):
        # Wait on a publish signal or a pending retry deadline. No product scan.
        while not self.stop.is_set():
            self.wake.clear()
            try:
                self.flush()
                due = self.shop.next_due()
            except sqlite3.OperationalError:
                self.counts["storage_retries"] += 1
                self.stop.wait(0.2)
                continue
            if not self.stop.is_set():
                self.wake.wait(None if due is None else max(0, due - self.clock()))
