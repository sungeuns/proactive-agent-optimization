"""Read a single host-selected local Pocket inbox over stdio. No acknowledgement."""

import json
import re
import sqlite3
import sys
import time
from pathlib import Path

LEGACY, CURRENT = "2025-11-25", "2026-07-28"
PREFIX = "io.modelcontextprotocol/"
PROTOCOL, CAPS, INFO = (
    PREFIX + k for k in ("protocolVersion", "clientCapabilities", "clientInfo")
)
SERVER = {"name": "offerwatch-pocket", "version": "0.1.0"}
FEATURES = {"tools": {}}
MAX_LINE = 65536
MAX_INT = 2**53 - 1
SKU = r"[A-Za-z0-9][A-Za-z0-9._-]{0,47}"
POSITIVE = {"type": "integer", "minimum": 1, "maximum": MAX_INT}
FIELDS = {
    "status": {"const": "ready"},
    "revision": POSITIVE,
    "sku": {"type": "string", "pattern": "^" + SKU + "$"},
    "total": POSITIVE,
    "currency": {"const": "KRW"},
    "until": POSITIVE,
}


def schema(fields):
    return {
        "type": "object",
        "properties": fields,
        "required": list(fields),
        "additionalProperties": False,
    }


TOOL = {
    "name": "offerwatch_inbox",
    "description": (
        "Read the latest local price candidate without consuming it. "
        "An empty inbox means there is no current candidate. "
        "The until field is an exclusive UTC expiry in milliseconds. "
        "This result does not authorize sending a notification or placing an order."
    ),
    "inputSchema": schema({}),
    "outputSchema": {
        "type": "object",
        "oneOf": [schema({"status": {"const": "empty"}}), schema(FIELDS)],
    },
    "annotations": {
        "readOnlyHint": True,
        "destructiveHint": False,
        "openWorldHint": False,
        "idempotentHint": True,
    },
}


def _read(path):
    # Import only for a valid tools/call. Discovery does not open a database.
    from tools.offerwatch_renew_pocket import inbox

    return inbox(path)


def _project(value):
    if type(value) is dict:
        if value == {"status": "empty"}:
            return {"status": "empty"}
        if (
            value.keys() == FIELDS.keys()
            and type(value["status"]) is str
            and value["status"] == "ready"
            and type(value["currency"]) is str
            and value["currency"] == "KRW"
            and type(value["sku"]) is str
            and re.fullmatch(SKU, value["sku"])
            and all(
                type(value[k]) is int and 0 < value[k] <= MAX_INT
                for k in ("revision", "total", "until")
            )
        ):
            if time.time_ns() // 1_000_000 >= value["until"]:
                return {"status": "empty"}
            return {k: value[k] for k in FIELDS}
    raise ValueError("Invalid inbox result")


def _encode(value):
    return json.dumps(value, ensure_ascii=True, allow_nan=False, separators=(",", ":"))


def _call(path):
    try:
        data = _project(_read(path))
        return {
            "content": [{"type": "text", "text": _encode(data)}],
            "structuredContent": data,
            "isError": False,
        }
    except (
        AttributeError,
        ImportError,
        LookupError,
        TypeError,
        ValueError,
        RuntimeError,
        OverflowError,
        OSError,
        sqlite3.Error,
    ):
        # A storage exception can include the host's private path. No cached answer.
        return {
            "content": [{"type": "text", "text": "Inbox unavailable"}],
            "isError": True,
        }


def _error(key, code, message):
    return {"jsonrpc": "2.0", "id": key, "error": {"code": code, "message": message}}


class Session:
    def __init__(self, path):
        self.path = Path(path)
        if (
            not self.path.is_absolute()
            or ".." in self.path.parts
            or "\x00" in str(self.path)
        ):
            raise ValueError("Absolute local path required")
        self.phase = "new"

    def handle(self, msg):
        if (
            type(msg) is not dict
            or msg.get("jsonrpc") != "2.0"
            or type(msg.get("method")) is not str
            or msg.keys() - {"jsonrpc", "method", "id", "params"}
        ):
            return _error(None, -32600, "Invalid request")
        method = msg["method"]
        args = msg.get("params", {})
        if "id" not in msg:
            if (
                method == "notifications/initialized"
                and self.phase == "starting"
                and args in ({}, {"_meta": {}})
            ):
                self.phase = "ready"
            return None
        key = msg["id"]
        if type(key) not in (str, int):
            return _error(None, -32600, "Invalid request")
        invalid = _error(key, -32602, "Invalid params")
        if type(args) is not dict or type(args.get("_meta", {})) is not dict:
            return invalid
        args = args.copy()
        meta = args.pop("_meta", {})
        modern = PROTOCOL in meta
        result = {}
        if modern:
            if (
                meta.keys() - {PROTOCOL, CAPS, INFO}
                or type(meta.get(CAPS)) is not dict
                or type(meta.get(INFO, {})) is not dict
            ):
                return invalid
            if meta[PROTOCOL] != CURRENT:
                return _error(key, -32022, "Unsupported protocol version")
            result = {
                "resultType": "complete",
                "_meta": {PREFIX + "serverInfo": SERVER},
            }
        elif meta or method == "server/discover":
            return invalid
        if modern and method == "server/discover":
            if args:
                return invalid
            result.update(supportedVersions=[CURRENT, LEGACY], capabilities=FEATURES)
        elif not modern and method == "initialize":
            info = args.get("clientInfo")
            if (
                self.phase != "new"
                or args.keys() != {"clientInfo", "capabilities", "protocolVersion"}
                or type(args["protocolVersion"]) is not str
                or type(args["capabilities"]) is not dict
                or type(info) is not dict
                or not all(type(info.get(k)) is str for k in ("name", "version"))
            ):
                return invalid
            self.phase = "starting"
            result.update(
                protocolVersion=LEGACY, capabilities=FEATURES, serverInfo=SERVER
            )
        elif method == "ping":
            if args:
                return invalid
        elif method not in ("tools/list", "tools/call"):
            return _error(key, -32601, "Method not found")
        elif not modern and self.phase != "ready":
            return _error(key, -32002, "Not initialized")
        elif method == "tools/list":
            if args:
                return invalid
            result["tools"] = [TOOL]
            if modern:
                result.update(ttlMs=0, cacheScope="private")
        elif args in ({"name": TOOL["name"]}, {"name": TOOL["name"], "arguments": {}}):
            result.update(_call(self.path))
        else:
            return invalid
        return {"jsonrpc": "2.0", "id": key, "result": result}


def _reject(_):
    raise ValueError("Invalid number")


def _unique(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("Duplicate key")
    return data


def serve(session, src, dst):
    while raw := src.readline(MAX_LINE + 1):
        terminal = len(raw) > MAX_LINE or not raw.endswith(b"\n")
        try:
            if terminal:
                raise ValueError("Incomplete frame")
            msg = json.loads(
                raw.decode("utf-8"),
                object_pairs_hook=_unique,
                parse_float=_reject,
                parse_constant=_reject,
            )
            result = session.handle(msg)
        except (ValueError, RecursionError, OverflowError):
            result = _error(None, -32700, "Parse error")
        if result is not None:
            dst.write(_encode(result).encode("ascii") + b"\n")
            dst.flush()
        if terminal:
            break


def main(args=None):
    args = sys.argv[1:] if args is None else args
    if len(args) != 1:
        return 2
    try:
        serve(Session(args[0]), sys.stdin.buffer, sys.stdout.buffer)
    except (OSError, TypeError, ValueError):
        return 2
    return 0


if __name__ == "__main__":
    if not __package__:
        # Isolated source invocation has no package root on sys.path.
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    raise SystemExit(main())
