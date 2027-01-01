"""Public local journal updates for MCP 2025-11-25 and 2026-07-28 clients."""

import json
import os
import sys
from select import select
from time import monotonic

from tools import offerwatch_catch_finish_mcp as base

INTERVAL = 0.075
URIS = (base.LATEST, base.JOURNAL)
SUBSCRIBE = "resources/subscribe"
UNSUBSCRIBE = "resources/unsubscribe"
UPDATED = "notifications/resources/updated"
ACK = "notifications/subscriptions/acknowledged"
CURRENT = "2026-07-28"
PREFIX = "io.modelcontextprotocol/"
PROTOCOL = PREFIX + "protocolVersion"
CAPS = PREFIX + "clientCapabilities"
INFO = PREFIX + "clientInfo"
SUB_ID = PREFIX + "subscriptionId"
SERVER = {"name": "offerwatch-pages", "version": "0.1.0"}
ERRORS = (RuntimeError, *base.ERRORS)


def signal(method, key, **params):
    if key is not None:
        params["_meta"] = {SUB_ID: key}
    return {"jsonrpc": "2.0", "method": method, "params": params}


class Session(base.Session):
    """None selects the legacy subscription. Modern listeners have request IDs."""

    def __init__(self, series, path):
        super().__init__(series, path)
        self.subscriptions = {}
        self.signature = None

    def public(self, uri):
        # Enforce append-only publication, without acknowledging a legacy card.
        raw = base.load(self.path)
        n = self.seen["bytes"]
        base.need(
            len(raw) >= n
            and base.follow.stamp(memoryview(raw)[:n]) == self.seen["sha256"]
        )
        if len(raw) > n:
            self.seen = base.metadata(raw, self.series)
        if uri == base.LATEST:
            return base.encode(self.seen).decode("ascii")
        base.need(uri == base.JOURNAL)
        return raw.decode("ascii")

    def watch(self, key, uris):
        self.public(base.LATEST)
        for uri in uris:
            self.subscriptions.setdefault((key, uri), self.seen["sha256"])
        self.signature = None

    def handle(self, msg):
        if type(msg) is not dict:
            return super().handle(msg)
        method = msg.get("method")
        params = msg.get("params", {})
        meta = params.get("_meta", {}) if type(params) is dict else {}
        if method == "notifications/cancelled" and "id" not in msg:
            if msg.get("jsonrpc") == "2.0" and type(params) is dict:
                key = params.get("requestId")
                if type(key) in (str, int):
                    for uri in URIS:
                        self.subscriptions.pop((key, uri), None)
            return None
        if method in ("server/discover", "subscriptions/listen") or (
            type(meta) is dict and PROTOCOL in meta
        ):
            return self.current(msg, method, params, meta)

        # Finish validates legacy envelopes, request IDs and params before dispatch.
        result = super().handle(msg)
        if result is None:
            return None
        if method == "initialize" and "result" in result:
            result["result"]["capabilities"]["resources"]["subscribe"] = True
        if (
            method not in (SUBSCRIBE, UNSUBSCRIBE)
            or result.get("error", {}).get("code") != -32601
        ):
            return result
        key = msg["id"]
        if self.phase != "ready":
            return base.error(key, -32002, "Not initialized")
        uri = params.get("uri")
        if type(uri) is not str or params.keys() - {"uri", "_meta"}:
            return base.error(key, -32602, "Invalid params")
        if uri not in URIS:
            return base.error(key, -32002, "Resource not found")
        if method == UNSUBSCRIBE:
            self.subscriptions.pop((None, uri), None)
        elif (None, uri) not in self.subscriptions:
            try:
                self.watch(None, [uri])
            except ERRORS:
                return base.error(key, -32001, "Refresh public metadata")
        return {"jsonrpc": "2.0", "id": key, "result": {}}

    def current(self, msg, method, params, meta):
        # Modern reads are independent. Match card and body bytes at the client.
        key = msg.get("id")
        if (
            msg.get("jsonrpc") != "2.0"
            or type(method) is not str
            or type(key) not in (int, str)
            or msg.keys() - {"id", "jsonrpc", "method", "params"}
        ):
            return base.error(None, -32600, "Invalid request")
        invalid = base.error(key, -32602, "Invalid params")
        if (
            type(params) is not dict
            or type(meta) is not dict
            or type(meta.get(PROTOCOL)) is not str
        ):
            return invalid
        if meta[PROTOCOL] != CURRENT:
            err = base.error(key, -32022, "Unsupported protocol version")
            err["error"]["data"] = {
                "supported": [CURRENT, base.VERSION],
                "requested": meta[PROTOCOL],
            }
            return err
        if type(meta.get(CAPS)) is not dict or (
            INFO in meta and type(meta[INFO]) is not dict
        ):
            return invalid
        args = {k: v for k, v in params.items() if k != "_meta"}
        result = {
            "resultType": "complete",
            "ttlMs": 0,
            "cacheScope": "private",
            "_meta": {PREFIX + "serverInfo": SERVER},
        }
        if method == "subscriptions/listen":
            filt = args.get("notifications")
            if (
                args.keys() != {"notifications"}
                or type(filt) is not dict
                or filt.keys() != {"resourceSubscriptions"}
            ):
                return invalid
            uris = filt["resourceSubscriptions"]
            if (
                type(uris) is not list
                or not 1 <= len(uris) <= 2
                or not all(u in URIS for u in uris)
                or len(set(uris)) != len(uris)
            ):
                return invalid
            active = {k for k, _ in self.subscriptions if k is not None}
            if key in active or len(active) >= 16:
                return invalid
            try:
                self.watch(key, uris)
            except ERRORS:
                return base.error(key, -32603, "Public journal unavailable")
            return signal(ACK, key, notifications=filt)
        if method == "resources/read":
            uri = args.get("uri")
            if args.keys() != {"uri"} or uri not in URIS:
                return invalid
            try:
                text = self.public(uri)
            except ERRORS:
                return base.error(key, -32603, "Public journal unavailable")
            mime = base.RESOURCES[URIS.index(uri)]["mimeType"]
            result["contents"] = [{"uri": uri, "mimeType": mime, "text": text}]
        elif method not in (
            "server/discover",
            "resources/list",
            "resources/templates/list",
        ):
            return base.error(key, -32601, "Method not found")
        elif args:
            return invalid
        elif method == "server/discover":
            result.update(
                supportedVersions=[CURRENT, base.VERSION],
                capabilities={"resources": {"subscribe": True}},
            )
        elif method == "resources/list":
            result["resources"] = [r.copy() for r in base.RESOURCES]
        else:
            result["resourceTemplates"] = []
        return {"jsonrpc": "2.0", "id": key, "result": result}

    def updates(self):
        if not self.subscriptions:
            return []
        signature = None
        try:
            info = self.path.lstat()
            signature = (
                info.st_dev,
                info.st_ino,
                info.st_size,
                info.st_mtime_ns,
                info.st_ctime_ns,
            )
            if signature == self.signature:
                return []
            self.public(base.LATEST)
        except OSError:
            # A replacement can race open/stat. Retry on the next tick.
            self.signature = None
            return []
        except (RuntimeError, ValueError, TypeError, OverflowError):
            # Broken versions are not updates. Wait for a change to this file.
            self.signature = signature
            return []
        self.signature = signature
        events = []
        for uri in URIS:
            for pair, prior in self.subscriptions.items():
                if pair[1] == uri and prior != self.seen["sha256"]:
                    self.subscriptions[pair] = self.seen["sha256"]
                    events.append(signal(UPDATED, pair[0], uri=uri))
        return events


def serve(session, stream, out):
    """Process complete lines without blocking idle subscribers on a partial line."""

    def send(msg):
        if msg is not None:
            out.write(base.encode(msg) + b"\n")
            out.flush()

    deadline = monotonic() + INTERVAL
    fd = stream.fileno()
    buffer = bytearray()
    while True:
        timeout = None
        if session.subscriptions:
            timeout = max(0, deadline - monotonic())
        if select([fd], [], [], timeout)[0]:
            chunk = os.read(fd, 8192)
            if not chunk:
                if buffer:
                    send(base.error(None, -32700, "Parse error"))
                return
            buffer.extend(chunk)
            while buffer:
                pos = buffer.find(b"\n")
                if pos >= base.LINE_LIMIT or (
                    pos < 0 and len(buffer) >= base.LINE_LIMIT
                ):
                    send(base.error(None, -32700, "Parse error"))
                    return
                if pos < 0:
                    break
                raw = buffer[:pos]
                del buffer[: pos + 1]
                try:
                    packet = json.loads(
                        raw.decode("utf-8"),
                        object_pairs_hook=base.unique,
                        parse_float=base.reject,
                        parse_constant=base.reject,
                    )
                except (ValueError, RecursionError):
                    send(base.error(None, -32700, "Parse error"))
                else:
                    send(session.handle(packet))
        if session.subscriptions and monotonic() >= deadline:
            for notice in session.updates():
                send(notice)
            deadline = monotonic() + INTERVAL


def run(args=None):
    try:
        if args is None:
            args = sys.argv[1:]
            if args[:1] == ["mcp"] and len(args) == 3:
                args = args[1:]
        series, path = args
        serve(Session(series, path), sys.stdin.buffer, sys.stdout.buffer)
    except ERRORS:
        print("hold", file=sys.stderr)
        raise SystemExit(2) from None


if __name__ == "__main__":
    run()
