"""Public SQLite snapshots over local MCP. Watch the head, read by saved token."""

import re
import sqlite3
import sys
from time import monotonic

from tools import offerwatch_catch_bridge as board
from tools import offerwatch_catch_delta as delta
from tools import offerwatch_catch_origin_mcp as protocol

HEAD = "offerwatch://local/head"
UPDATES = "offerwatch://local/updates"
BASE = re.compile(re.escape(UPDATES) + "/[0-9a-f]{64}")
MIME = "application/json"
RESOURCES = [
    {"uri": HEAD, "name": "Current offer revision", "mimeType": MIME},
    {"uri": UPDATES, "name": "All current offers", "mimeType": MIME},
]
TEMPLATE = {
    "uriTemplate": UPDATES + "/{base}",
    "name": "Offer changes since base",
    "mimeType": MIME,
}
SERVER = {"name": "offerwatch-delta", "version": "0.1.0"}
ERRORS = (*protocol.ERRORS, sqlite3.Error, KeyError, IndexError, AttributeError)
RECHECK_SECONDS = 2


def route(request):
    """Reuse the one-resource protocol validator. Only HEAD is subscribable."""
    if type(request) is not dict or type(request.get("params")) is not dict:
        return request, HEAD
    params = request["params"]
    method = request.get("method")
    if method == "subscriptions/listen":
        allowed = params.get("notifications") == {"resourceSubscriptions": [HEAD]}
        target = {"resourceSubscriptions": [protocol.URI]} if allowed else {}
        return {**request, "params": {**params, "notifications": target}}, HEAD
    if method not in ("resources/read", "resources/subscribe", "resources/unsubscribe"):
        return request, HEAD
    uri = params.get("uri")
    if type(uri) is not str:
        return request, HEAD
    allowed = uri == HEAD or (
        method == "resources/read" and (uri == UPDATES or BASE.fullmatch(uri))
    )
    # An unrecognized URI must never alias the underlying validator's own URI.
    mapped = protocol.URI if allowed else ""
    return {**request, "params": {**params, "uri": mapped}}, uri if allowed else HEAD


class Session(protocol.Session):
    target = HEAD
    last_marker = None
    recheck = 0

    def read(self):
        try:
            board.check(
                self.path.resolve(strict=True) == self.path and self.path.is_file()
            )
            if self.target == HEAD:
                data = delta.head(self.path)
                board.fields(data, delta.HEAD)
            else:
                base = (
                    None if self.target == UPDATES else self.target[len(UPDATES) + 1 :]
                )
                data = delta.answer(self.path, base)
            scope = board.context(data)
            at, token = data["at"], data["token"]
            board.num(at, 1, 4102444800)
            delta.check_token(token)
            if self.scope is not None:
                board.check(
                    self.scope == scope
                    and (self.at < at or (self.at == at and self.token == token))
                )
            body = board.encode(data).decode("ascii")
            self.scope, self.at, self.token = scope, at, token
            return body
        except ERRORS:
            raise ValueError("Public offers unavailable") from None

    def updates(self):
        if not self.listeners:
            return []
        # A read is always validated. For idle polls of an unchanged, plain
        # SQLite file, avoid repeatedly decoding and hashing the whole catalog.
        # Bypass the shortcut during WAL and rollback-journal activity.
        try:
            now = monotonic()
            marker = protocol.signature(self.path.lstat())
            sidecar = any(
                self.path.with_name(self.path.name + suffix).exists()
                for suffix in ("-wal", "-journal")
            )
            if sidecar or now >= self.recheck or marker != self.last_marker:
                self.read()
                self.last_marker = None if sidecar else marker
                self.recheck = now + RECHECK_SECONDS
        except (OSError, ValueError):
            self.last_marker = None
            return []
        result = []
        for key, prior in self.listeners.items():
            if self.at > prior:
                result.append(
                    protocol.notice("notifications/resources/updated", key, uri=HEAD)
                )
                self.listeners[key] = self.at
        return result

    def handle(self, request):
        # This is a single-threaded stdio loop. Keep the selected read URI local
        # to one request, including when the validator rejects a malformed call.
        forwarded, self.target = route(request)
        uri = self.target
        try:
            reply = super().handle(forwarded)
        finally:
            self.target = HEAD
        if reply is None or "error" in reply:
            return reply
        if "method" in reply:
            reply["params"]["notifications"] = {"resourceSubscriptions": [HEAD]}
            return reply
        result = reply["result"]
        if "serverInfo" in result:
            result["serverInfo"] = SERVER
        if "_meta" in result:
            result["_meta"][protocol.PREFIX + "serverInfo"] = SERVER
        if "resources" in result:
            result["resources"] = RESOURCES
        if "resourceTemplates" in result:
            result["resourceTemplates"] = [TEMPLATE]
        if "contents" in result:
            result["contents"][0]["uri"] = uri
        return reply


def main(path):
    try:
        protocol.serve(Session(path), sys.stdin.buffer, sys.stdout.buffer)
    except ERRORS:
        print("hold", file=sys.stderr)
        raise SystemExit(2) from None


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) == 2 else "")
