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

from . import __version__
from .core import (
    EVENT,
    LEASE,
    LIMIT,
    MERCHANT,
    Agent,
    Grant,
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
MAX_RECOVERY = 100
MAX_REVISION_RESPONSE = 32768
LEGACY = "2025-03-26"
MODERN = "2026-07-28"
VERSION = "io.modelcontextprotocol/protocolVersion"
# Optional local metadata. A relative TTL is measured by the publisher.
# The absolute cap carries the earlier owner deadline across transport delay.
LEASE_CAP = "pao.example/leaseExpiresAt"
CLIENT_INFO = "io.modelcontextprotocol/clientInfo"
CLIENT_CAPS = "io.modelcontextprotocol/clientCapabilities"
SERVER_INFO = {"name": "pao-local", "version": __version__}
CAPABILITIES = {"events": {}, "tools": {}}
EVENTS_EXTENSION = "io.modelcontextprotocol/events"
UNAVAILABLE = (TimeoutError, OSError, HTTPException, sqlite3.OperationalError)


def schema(properties):
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


CODE = {"type": "string", "pattern": "^[A-Za-z0-9_.-]{1,64}$"}
SKU = {"type": "string", "pattern": "^(?![.]{1,2}$)[A-Za-z0-9_.-]{1,64}$"}
POSITIVE = {"type": "integer", "minimum": 1, "maximum": LIMIT}
QUOTE_TOOL = {
    "name": "get_offer",
    "description": "Read one current demo-region quote by exact SKU. The total includes shipping and mandatory charges.",
    "inputSchema": schema({"sku": SKU}),
    "outputSchema": schema(
        {
            "merchant": {"type": "string", "const": MERCHANT},
            "sku": SKU,
            "version": POSITIVE,
            "currency": {"type": "string", "const": "KRW"},
            "total": POSITIVE,
            "stock": {"type": "boolean"},
            "valid_until": {
                **POSITIVE,
                "description": "Exclusive expiry in Unix seconds.",
            },
        }
    ),
    "annotations": {"readOnlyHint": True, "openWorldHint": False},
}
CATALOG = {
    "name": EVENT,
    "description": "An offer version changed. Verify current terms.",
    "delivery": ["webhook"],
    "inputSchema": schema({"sku": SKU, "grant": CODE}),
    "payloadSchema": schema(
        {
            "merchant": {"const": MERCHANT},
            "sku": SKU,
            "version": POSITIVE,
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


def _request(server, method, path, body=b"", headers=None, *, expect_json=True):
    # Never dereference a URL supplied by either side of the protocol.
    conn = HTTPConnection("127.0.0.1", server.server_port, timeout=3)
    try:
        conn.request(
            method, path, body, {"Content-Type": "application/json", **(headers or {})}
        )
        result = conn.getresponse()
        if not expect_json:
            # Ordinary webhook acknowledgments are defined by status alone.
            return result.status, {}
        limit = (
            MAX_REVISION_RESPONSE
            if (method, path) == ("POST", "/lab/revisions")
            else MAX_BODY
        )
        data = result.read(limit + 1)
        require(len(data) <= limit)
        return result.status, json.loads(
            data, object_pairs_hook=unique_fields
        ) if data else {}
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
        if status == 405:
            self.send_header("Allow", "POST")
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


def modern_error(headers, method, params):
    """Validate the mirrors used by this subset of MCP Streamable HTTP."""
    meta = params.get("_meta") if type(params) is dict else None
    version = headers.get("MCP-Protocol-Version")
    if version not in (None, MODERN):
        return {
            "code": -32022,
            "message": "Unsupported protocol version",
            "data": {"supported": [MODERN, LEGACY], "requested": version},
        }
    if (
        headers.get_all("MCP-Protocol-Version") != [MODERN]
        or type(meta) is not dict
        or meta.get(VERSION) != MODERN
        or headers.get_all("Mcp-Method") != [method]
    ):
        return {"code": -32020, "message": "Header mismatch"}
    info = meta.get(CLIENT_INFO)
    if (
        type(info) is not dict
        or type(meta.get(CLIENT_CAPS)) is not dict
        or not all(
            isinstance(info.get(k), str) and info[k] for k in ("name", "version")
        )
    ):
        return {"code": -32602, "message": "Invalid client metadata"}
    extensions = meta[CLIENT_CAPS].get("extensions", {})
    if type(extensions) is not dict:
        return {"code": -32602, "message": "Invalid client extensions"}
    event_call = method in ("events/subscribe", "events/unsubscribe")
    mirror = event_call and (EVENTS_EXTENSION in extensions or "Mcp-Name" in headers)
    if (method == "tools/call" or mirror) and headers.get_all("Mcp-Name") != [
        params.get("name")
    ]:
        return {"code": -32020, "message": "Header mismatch"}
    return None


class CallbackError(Exception):
    """Endpoint verification failed before subscription storage."""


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
        # Setup interrupted before activation never grants delivery on restart.
        for sid in self.agent.pending_groups():
            self.agent.revoke(sid)
            self._cleanup(sid)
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

    def current_offer(self, sku):
        require(token(sku) and sku not in (".", ".."))
        self.counts["offer_reads"] += 1
        quote = check_offer(self.shop.read(sku))
        require(
            quote["sku"] == sku
            and quote["currency"] == "KRW"
            and self.clock() < quote["valid_until"],
            "current quote unavailable",
        )
        return quote

    def merchant_route(self, method, path, headers, msg, raw):
        if method == "GET" and path.startswith("/offers/"):
            sku = path[len("/offers/") :]
            try:
                return 200, self.current_offer(sku)
            except (KeyError, ValueError):
                return 404, {"error": "current quote unavailable"}
        if method == "GET" and path.startswith("/lab/revisions/"):
            # An agent must also advance its local cursor past invalidated
            # offers. This authenticated ledger is never a public quote tool.
            authorize(headers, self.user_key)
            sku = path[len("/lab/revisions/") :]
            require(token(sku) and sku not in (".", ".."))
            self.counts["offer_reads"] += 1
            return 200, self.shop.read(sku)
        if method == "POST" and path == "/lab/revisions":
            authorize(headers, self.user_key)
            require(set(msg) == {"skus"})
            skus = msg["skus"]
            require(type(skus) is list and 1 <= len(skus) <= MAX_RECOVERY)
            require(all(token(s) and s not in (".", "..") for s in skus))
            require(len(skus) == len(set(skus)))
            self.counts["offer_reads"] += len(skus)
            self.counts["recovery_requests"] += 1
            return 200, {"revisions": self.shop.revisions(skus)}
        if method == "POST" and path == "/publish":
            authorize(headers, self.admin)
            with self.publication:
                count = self.shop.change(msg)
            self.wake.set()
            return 200, {"queued": count}
        if method == "GET" and path == "/mcp":
            return 405, {}  # No standalone server-sent event stream.
        if method != "POST" or path != "/mcp":
            return 404, {}
        authorize(headers, self.user_key)
        require(msg.get("jsonrpc") == "2.0" and isinstance(msg.get("method"), str))
        if msg["method"] == "notifications/initialized":
            return 202, None
        rid = msg.get("id")
        require(type(rid) in (int, str))
        reply = {"jsonrpc": "2.0", "id": rid}
        params = msg.get("params", {})
        method = msg["method"]
        meta = params.get("_meta") if type(params) is dict else None
        modern = (
            method == "server/discover"
            or headers.get("MCP-Protocol-Version") not in (None, LEGACY)
            or (isinstance(meta, dict) and VERSION in meta)
        )
        if modern:
            error = modern_error(headers, method, params)
            if error:
                return 400, {**reply, "error": error}
        try:
            if modern and method == "initialize":
                raise NotImplementedError
            result = self.rpc_method(method, params)
            if modern and method == "tools/list":
                result.update(ttlMs=0, cacheScope="private")
            reply["result"] = {"resultType": "complete", **result} if modern else result
        except (ValueError, TypeError, KeyError):
            reply["error"] = {"code": -32602, "message": "Invalid params"}
        except NotImplementedError:
            reply["error"] = {"code": -32601, "message": "Unknown method"}
            if modern:
                return 404, reply
        except CallbackError as error:
            reply["error"] = {
                "code": -32015,
                "message": "CallbackEndpointError",
                "data": {"reason": str(error)},
            }
        return 200, reply

    def rpc_method(self, method, params):
        require(type(params) is dict)
        if method == "initialize":
            return {
                "protocolVersion": LEGACY,
                "capabilities": CAPABILITIES,
                "serverInfo": SERVER_INFO,
            }
        if method == "server/discover":
            return {
                "resultType": "complete",
                "supportedVersions": [MODERN],
                "capabilities": {
                    **CAPABILITIES,
                    "extensions": {EVENTS_EXTENSION: {}},
                },
                "_meta": {"io.modelcontextprotocol/serverInfo": SERVER_INFO},
            }
        if method == "tools/list":
            return {"tools": [QUOTE_TOOL]}
        if method == "tools/call":
            require(params["name"] == QUOTE_TOOL["name"])
            args = params["arguments"]
            require(type(args) is dict and set(args) == {"sku"})
            sku = args["sku"]
            require(token(sku) and sku not in (".", ".."))
            try:
                quote = self.current_offer(sku)
            except (KeyError, ValueError):
                return {
                    "content": [
                        {"type": "text", "text": "Current KRW quote unavailable."}
                    ],
                    "isError": True,
                }
            return {
                "content": [{"type": "text", "text": encode(quote).decode()}],
                "structuredContent": quote,
                "isError": False,
            }
        if method == "events/list":
            return {"events": [CATALOG]}
        if method not in ("events/subscribe", "events/unsubscribe"):
            raise NotImplementedError
        require(params["name"] == EVENT and params.get("cursor") is None)
        args, dest = params["arguments"], params["delivery"]
        require(type(args) is dict and set(args) == {"grant", "sku"})
        require(
            type(dest) is dict
            and dest.get("url") == self.callback
            # The official Events SDK sends only the target URL when stopping.
            and (
                dest.get("mode") == "webhook"
                or (method == "events/unsubscribe" and set(dest) == {"url"})
            )
        )
        sku, grant = args["sku"], args["grant"]
        require(token(sku) and sku not in (".", "..") and token(grant))
        sid = identifier(grant, sku, self.callback)
        if method == "events/unsubscribe":
            self.shop.cancel(sid)
            return {}
        secret = dest["secret"]
        signing_key(secret)
        ttl_ms = params.get("ttlMs")
        require(ttl_ms is None or integer(ttl_ms, 1000))
        ttl = LEASE if ttl_ms is None else min(LEASE, ttl_ms // 1000)
        meta = params.get("_meta", {})
        require(type(meta) is dict)
        cap = meta.get(LEASE_CAP)
        require(LEASE_CAP not in meta or integer(cap))
        end = self.clock() + ttl
        if cap is not None:
            end = min(end, cap)
        require(self.clock() < end, "expired subscription")
        with self.shop.registering(sid):
            self.verify_callback(sid, secret)
            return self.shop.register(sid, sku, secret, ttl, end, cap)

    def verify_callback(self, sid, secret):
        challenge = secrets.token_urlsafe(24)
        body = encode({"type": "verification", "challenge": challenge})
        auth = signed(
            secret, sid, "verify_" + secrets.token_hex(12), self.clock(), body
        )
        try:
            status, answer = self.post_hint(body, auth, verification=True)
        except TimeoutError as exc:
            raise CallbackError("timeout") from exc
        except (OSError, HTTPException, ValueError, RecursionError) as exc:
            raise CallbackError("challenge_failed") from exc
        echo = answer.get("challenge") if type(answer) is dict else None
        if (
            not 200 <= status < 300
            or type(echo) is not str
            or not echo.isascii()
            or not hmac.compare_digest(echo, challenge)
        ):
            raise CallbackError("challenge_failed")

    def post_hint(self, body, headers, *, verification=False):
        return _request(
            self.receiver, "POST", "/events", body, headers, expect_json=verification
        )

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
            self.agent.note_change(sid, data["version"])
            return 503, {}
        if w["state"] == "complete" and self.clock() < w["expires"]:
            return 200, {}
        if w["state"] != "active" or self.clock() >= w["expires"]:
            return 410, {}
        if data["version"] <= w["version"] or self.agent.seen(sid, eid):
            return 200, {}
        self.agent.note_change(sid, data["version"])
        with self.publication:
            # Recovery, another delivery or a stop may have won the lock.
            current = self.agent.watch(sid)
            if self.clock() >= current["expires"]:
                return 410, {}
            if current["state"] != "active":
                return (200 if current["state"] == "complete" else 410), {}
            if current["version"] >= data["version"] or self.agent.seen(sid, eid):
                return 200, {}
            try:
                snapshot = self.snapshot(current["sku"])
            except (ValueError, RecursionError):
                # The signed hint was valid. A malformed upstream quote is
                # not a client error. Retry without consuming the hint.
                return 503, {}
            decision = self.agent.decide(sid, snapshot, data["version"], eid)
        if decision == "behind":
            return 503, {}
        return 200, {}

    def snapshot(self, sku):
        require(token(sku))
        status, obj = _request(
            self.store, "GET", "/lab/revisions/" + sku, headers=bearer(self.user_key)
        )
        if status != 200:
            raise ConnectionError("snapshot unavailable")
        require(check_offer(obj)["sku"] == sku)
        return obj

    def _revisions(self, skus):
        status, payload = _request(
            self.store,
            "POST",
            "/lab/revisions",
            encode({"skus": skus}),
            bearer(self.user_key),
        )
        require(
            status == 200 and type(payload) is dict and set(payload) == {"revisions"}
        )
        quotes = payload["revisions"]
        require(type(quotes) is list and len(quotes) == len(skus))
        by_sku = {check_offer(quote)["sku"]: quote for quote in quotes}
        require(set(by_sku) == set(skus))
        return by_sku

    def recover(self):
        """Redeem up to 100 previously approved reads. An error still spends the approvals."""
        with self.publication:
            grants, more = self.agent.claim_recovery(MAX_RECOVERY)
            skus = sorted({g["sku"] for g in grants})
            result = {
                "claimed": len(grants),
                "resources": len(skus),
                "more": more,
                "failed": 0,
            }
            if not grants:
                return result
            try:
                quotes = self._revisions(skus)
            except (OSError, HTTPException, ValueError, RecursionError):
                result["failed"] = len(grants)
                return result
            # Each grant commits independently. The shared response never
            # substitutes for the current grant or its signed revision floor.
            decisions = Counter(
                self.agent.decide(
                    g["id"], quotes[g["sku"]], g["version"], "local:recovery"
                )
                for g in grants
            )
            result.update(decisions)
            return result

    def rpc(self, method, params=None, *, modern=False):
        headers = bearer(self.user_key)
        params = dict(params or {})
        if modern or method == "server/discover":
            headers.update(
                {
                    "MCP-Protocol-Version": MODERN,
                    "Mcp-Method": method,
                    "Accept": "application/json, text/event-stream",
                }
            )
            if method in ("tools/call", "events/subscribe", "events/unsubscribe"):
                headers["Mcp-Name"] = params["name"]
            params["_meta"] = {
                **params.get("_meta", {}),
                VERSION: MODERN,
                CLIENT_CAPS: {},
                CLIENT_INFO: {"name": "pao-lab-client", "version": __version__},
            }
        query = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
        status, result = _request(self.store, "POST", "/mcp", encode(query), headers)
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
            params["_meta"] = {LEASE_CAP: w["expires"]}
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
        self._activate(sid, sku, baseline["version"])
        return sid

    def watch_group(self, sku, grants, *, ttl=3600):
        """Share one public quote for simultaneous grants in this single-context lab."""
        require(integer(ttl) and ttl <= LEASE)
        require(type(grants) in (list, tuple) and 1 <= len(grants) <= 1000)
        requests = tuple(grants)
        require(all(type(r) is Grant and r.approved is True for r in requests))
        baseline = self.snapshot(sku)
        require(baseline["currency"] == "KRW", "demo requires a KRW offer")
        sid, members = self.agent.propose_group(
            baseline, self.callback, self.clock() + ttl, requests
        )
        self._activate(sid, sku, baseline["version"])
        return members

    def withdraw(self, member):
        sid = self.agent.withdraw(member)
        if sid is not None:
            self.rpc("events/unsubscribe", self.params(sid, False))

    def _cleanup(self, sid):
        try:
            self.rpc("events/unsubscribe", self.params(sid, False))
        except (OSError, HTTPException, sqlite3.OperationalError, ValueError):
            self.counts["cleanup_failures"] += 1

    def _activate(self, sid, sku, version):
        try:
            result = self.rpc("events/subscribe", self.params(sid))
            require(result["id"] == sid)
            with self.publication:
                self.agent.decide(
                    sid,
                    self.snapshot(sku),
                    version,
                    "reconcile",
                    activate=True,
                )
        except Exception:
            self.agent.revoke(sid)
            self._cleanup(sid)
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
            # Only keep identifiers between sends. A slow POST can outlive
            # another event's authorization, subscription lease or freshness.
            pending = [row["event_id"] for row in self.shop.ready()]
            for event_id in pending:
                item = self.shop.for_dispatch(event_id)
                if item is None:
                    continue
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
