"""Read and watch one seller-selected public board over local MCP stdio."""

import json
import os
import stat
import sys
from pathlib import Path
from select import select
from time import monotonic

from tools import offerwatch_catch_bridge as board

URI = "offerwatch://local/board"
RESOURCE = {"uri": URI, "name": "Public offers", "mimeType": "application/json"}
SERVER = {"name": "offerwatch-origin", "version": "0.1.0"}
FEATURES = {"resources": {"subscribe": True}}
LEGACY, CURRENT = "2025-11-25", "2026-07-28"
PREFIX = "io.modelcontextprotocol/"
PROTOCOL = PREFIX + "protocolVersion"
CAPS = PREFIX + "clientCapabilities"
INFO = PREFIX + "clientInfo"
SUB_ID = PREFIX + "subscriptionId"
INTERVAL = 0.1
LINE_LIMIT = 65536
ERRORS = (OSError, ValueError, TypeError, RuntimeError, OverflowError)


def signature(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def load(path):
    """Only regular, stable snapshots in an operator-controlled directory."""
    board.check(path.resolve(strict=True) == path)
    info = path.lstat()
    board.check(stat.S_ISREG(info.st_mode) and 0 < info.st_size <= board.LIMIT)
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    fd = os.open(path, flags)
    try:
        before = signature(info)
        board.check(signature(os.fstat(fd)) == before)
        with os.fdopen(fd, "rb", closefd=False) as stream:
            raw = stream.read(info.st_size + 1)
        board.check(len(raw) == info.st_size)
        board.check(signature(os.fstat(fd)) == signature(path.lstat()) == before)
    finally:
        os.close(fd)
    return board.validate(board.read(raw)), before


def error(key, code, message):
    return {"jsonrpc": "2.0", "id": key, "error": {"code": code, "message": message}}


def notice(method, key, **params):
    if key is not None:
        params["_meta"] = {SUB_ID: key}
    return {"jsonrpc": "2.0", "method": method, "params": params}


class Session:
    def __init__(self, path):
        self.path = Path(path).absolute()
        self.scope = None
        self.phase = "new"
        self.listeners = {}
        self.read()

    def read(self):
        data, stamp = load(self.path)
        scope = board.context(data)
        at = data["at"]
        text = board.encode(data).decode("ascii")
        if self.scope is not None:
            board.check(self.scope == scope)
            board.check(at > self.at or (at == self.at and text == self.text))
        self.scope, self.at, self.text, self.stamp = scope, at, text, stamp
        self.rejected = None
        return text

    def updates(self):
        if not self.listeners:
            return []
        stamp = None
        try:
            stamp = signature(self.path.lstat())
            if stamp == self.rejected:
                return []
            if stamp != self.stamp:
                self.read()
        except OSError:
            # Retry transient races with the seller's atomic replacement.
            return []
        except (ValueError, TypeError, RuntimeError, OverflowError):
            # Do not keep parsing the same invalid file on every timer tick.
            self.rejected = stamp
            return []
        # An intervening read must not consume another listener's pending update.
        result = []
        for key, previous in self.listeners.items():
            if previous < self.at:
                self.listeners[key] = self.at
                result.append(notice("notifications/resources/updated", key, uri=URI))
        return result

    def handle(self, request):
        if (
            type(request) is not dict
            or request.get("jsonrpc") != "2.0"
            or type(request.get("method")) is not str
            or request.keys() - {"jsonrpc", "id", "method", "params"}
        ):
            return error(None, -32600, "Invalid request")
        method = request["method"]
        params = request.get("params", {})
        if "id" not in request:
            if (
                method == "notifications/initialized"
                and self.phase == "starting"
                and params in ({}, {"_meta": {}})
            ):
                self.phase = "ready"
            if method == "notifications/cancelled" and type(params) is dict:
                key = params.get("requestId")
                if type(key) in (str, int):
                    self.listeners.pop(key, None)
            return None
        key = request["id"]
        if type(key) not in (int, str):
            return error(None, -32600, "Invalid request")
        invalid = error(key, -32602, "Invalid params")
        if type(params) is not dict or type(params.get("_meta", {})) is not dict:
            return invalid
        args = params.copy()
        meta = args.pop("_meta", {})
        current = PROTOCOL in meta
        result = {}
        if current:
            if (
                type(meta[PROTOCOL]) is not str
                or type(meta.get(CAPS)) is not dict
                or type(meta.get(INFO, {})) is not dict
                or meta.keys() - {PROTOCOL, CAPS, INFO}
            ):
                return invalid
            if meta[PROTOCOL] != CURRENT:
                return error(key, -32022, "Unsupported protocol version")
            result.update(
                resultType="complete",
                ttlMs=0,
                cacheScope="private",
                _meta={PREFIX + "serverInfo": SERVER},
            )
        elif meta or method in ("server/discover", "subscriptions/listen"):
            return invalid

        if current and method == "server/discover":
            if args:
                return invalid
            result.update(supportedVersions=[CURRENT, LEGACY], capabilities=FEATURES)
        elif not current and method == "initialize":
            info = args.get("clientInfo")
            if (
                self.phase != "new"
                or args.keys() != {"protocolVersion", "capabilities", "clientInfo"}
                or type(args["protocolVersion"]) is not str
                or type(args["capabilities"]) is not dict
                or type(info) is not dict
                or not all(type(info.get(k)) is str for k in ("name", "version"))
            ):
                return invalid
            self.phase = "starting"
            result.update(
                protocolVersion=LEGACY, serverInfo=SERVER, capabilities=FEATURES
            )
        elif method == "ping":
            if args:
                return invalid
        elif not current and self.phase != "ready":
            return error(key, -32002, "Not initialized")
        elif method in ("resources/list", "resources/templates/list"):
            if args:
                return invalid
            if method == "resources/list":
                result["resources"] = [RESOURCE]
            else:
                result["resourceTemplates"] = []
        elif method in (
            "resources/read",
            "resources/subscribe",
            "resources/unsubscribe",
            "subscriptions/listen",
        ):
            listening = method == "subscriptions/listen"
            if listening:
                if (
                    args != {"notifications": {"resourceSubscriptions": [URI]}}
                    or key in self.listeners
                    or len(self.listeners) >= 16
                ):
                    return invalid
            elif current and method != "resources/read":
                return error(key, -32601, "Method not found")
            elif args.keys() != {"uri"} or type(args["uri"]) is not str:
                return invalid
            elif args["uri"] != URI:
                return error(key, -32002, "Resource not found")
            if method == "resources/unsubscribe":
                self.listeners.pop(None, None)
            else:
                try:
                    text = self.read()
                except ERRORS:
                    return error(key, -32603, "Public board unavailable")
                if method == "resources/read":
                    result["contents"] = [
                        {"uri": URI, "mimeType": RESOURCE["mimeType"], "text": text}
                    ]
                elif listening:
                    self.listeners[key] = self.at
                    return notice(
                        "notifications/subscriptions/acknowledged", key, **args
                    )
                else:
                    self.listeners.setdefault(None, self.at)
        else:
            return error(key, -32601, "Method not found")
        return {"jsonrpc": "2.0", "id": key, "result": result}


def reject(_):
    raise ValueError("Invalid number")


def serve(session, stream, out):
    """Keep observing during idle periods and partial requests on POSIX pipes."""

    def send(message):
        if message is not None:
            out.write(board.encode(message) + b"\n")
            out.flush()

    fd = stream.fileno()
    buffer = bytearray()
    deadline = monotonic() + INTERVAL
    while True:
        wait = max(0, deadline - monotonic()) if session.listeners else None
        if select([fd], [], [], wait)[0]:
            chunk = os.read(fd, 8192)
            if not chunk:
                if buffer:
                    send(error(None, -32700, "Parse error"))
                return
            buffer.extend(chunk)
            while buffer:
                pos = buffer.find(b"\n")
                if pos >= LINE_LIMIT or (pos < 0 and len(buffer) >= LINE_LIMIT):
                    send(error(None, -32700, "Parse error"))
                    return
                if pos < 0:
                    break
                line = buffer[:pos]
                del buffer[: pos + 1]
                try:
                    request = json.loads(
                        line.decode("utf-8"),
                        object_pairs_hook=board.unique,
                        parse_float=reject,
                        parse_constant=reject,
                    )
                except (ValueError, RecursionError):
                    send(error(None, -32700, "Parse error"))
                else:
                    send(session.handle(request))
        if session.listeners and monotonic() >= deadline:
            for event in session.updates():
                send(event)
            deadline = monotonic() + INTERVAL


def main(path):
    try:
        board.check(hasattr(os, "O_NOFOLLOW") and hasattr(os, "O_NONBLOCK"))
        serve(Session(path), sys.stdin.buffer, sys.stdout.buffer)
    except ERRORS:
        print("hold", file=sys.stderr)
        raise SystemExit(2) from None


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) == 2 else "")
