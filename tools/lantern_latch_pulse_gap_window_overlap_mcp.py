"""Read one trusted local public price packet over MCP stdio. Offline pilot only."""

import json
import os
import re
import stat
import sys

VERSION = "2025-11-25"
URI = "offerwatch://local/prices"
MIME = "application/json"
PACKET_LIMIT = 2 * 1024 * 1024
LINE_LIMIT = 65536


def _need(condition):
    if not condition:
        raise ValueError("hold")


def _unique(pairs):
    result = dict(pairs)
    _need(len(result) == len(pairs))
    return result


def _reject(_):
    raise ValueError("hold")


def _decode(raw):
    return json.loads(
        raw.decode("utf-8"),
        object_pairs_hook=_unique,
        parse_constant=_reject,
        parse_float=_reject,
    )


def _encode(value):
    return json.dumps(value, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def _array(value, size):
    _need(type(value) is list and len(value) == size)


def parse(raw: bytes) -> list:
    """Verify canonical bytes and observable invariants, not provenance or stock."""
    _need(type(raw) is bytes and 0 < len(raw) <= PACKET_LIMIT and raw.isascii())
    try:
        packet = _decode(raw)
    except RecursionError:
        raise ValueError("hold") from None
    _array(packet, 4)
    tag, series, times, rows = packet
    _need(tag == "OfferWatch-Trail-1")
    _need(type(series) is str and re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]{0,47}", series))
    _need(type(times) is list and 2 <= len(times) <= 33)
    prior = 0
    for t in times:
        _need(type(t) is int and prior < t <= 9_999_999_999)
        prior = t
    _need(type(rows) is list and 1 <= len(rows) <= 2000)
    seen = set()
    previous = ""
    for row in rows:
        _array(row, 2)
        sku, points = row
        _need(
            type(sku) is str and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,49}", sku)
        )
        _need(previous < sku and sku.lower() not in seen)
        previous = sku
        seen.add(sku.lower())
        _need(type(points) is list and 1 <= len(points) <= len(times))
        last, high = -1, 1_000_000_000_000
        for point in points:
            _array(point, 2)
            index, amount = point
            _need(type(index) is int and last < index < len(times))
            _need(type(amount) is int and 0 < amount < high)
            last, high = index, amount
        _need(last == len(times) - 1)
    _need(_encode(packet) == raw)
    return packet


def load(path):
    """The operator controls the parent directory. Never reopen it on request."""
    _need(hasattr(os, "O_NOFOLLOW") and hasattr(os, "O_NONBLOCK"))
    original = os.lstat(path)
    _need(stat.S_ISREG(original.st_mode))
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        before = os.fstat(fd)
        _need(stat.S_ISREG(before.st_mode) and os.path.samestat(original, before))
        _need(0 < before.st_size <= PACKET_LIMIT)
        with os.fdopen(fd, "rb", closefd=False) as stream:
            raw = stream.read(before.st_size + 1)
        after = os.fstat(fd)
        _need(len(raw) == before.st_size == after.st_size)
        _need(
            before.st_mtime_ns == after.st_mtime_ns
            and before.st_ctime_ns == after.st_ctime_ns
        )
    finally:
        os.close(fd)
    parse(raw)
    return raw.decode("ascii")


def _fail(key, code, message):
    return {"jsonrpc": "2.0", "id": key, "error": {"code": code, "message": message}}


class Session:
    """One process serves the same immutable snapshot to every read."""

    def __init__(self, path):
        self.text = load(path)
        self.phase = "new"

    def handle(self, msg):
        if (
            type(msg) is not dict
            or msg.get("jsonrpc") != "2.0"
            or type(msg.get("method")) is not str
            or msg.keys() - {"jsonrpc", "method", "id", "params"}
        ):
            return _fail(None, -32600, "Invalid request")
        method, params = msg["method"], msg.get("params", {})
        if "id" not in msg:
            if (
                method == "notifications/initialized"
                and self.phase == "initializing"
                and params in ({}, {"_meta": {}})
            ):
                self.phase = "ready"
            return None
        key = msg["id"]
        if type(key) not in (int, str):
            return _fail(None, -32600, "Invalid request")
        invalid = _fail(key, -32602, "Invalid params")
        if type(params) is not dict or params.get("_meta", {}) != {}:
            return invalid
        args = {k: v for k, v in params.items() if k != "_meta"}
        if method == "initialize":
            client = args.get("clientInfo")
            if (
                self.phase != "new"
                or args.keys() != {"protocolVersion", "clientInfo", "capabilities"}
                or type(args["protocolVersion"]) is not str
                or type(args["capabilities"]) is not dict
                or type(client) is not dict
                or not all(type(client.get(k)) is str for k in ("name", "version"))
            ):
                return invalid
            self.phase = "initializing"
            result = {
                "protocolVersion": VERSION,
                "capabilities": {"resources": {}},
                "serverInfo": {"name": "offerwatch-trail", "version": "0.1.0"},
            }
        elif method == "ping":
            if args:
                return invalid
            result = {}
        elif method not in (
            "resources/list",
            "resources/templates/list",
            "resources/read",
        ):
            return _fail(key, -32601, "Method not found")
        elif self.phase != "ready":
            return _fail(key, -32002, "Not initialized")
        elif method == "resources/read":
            if args.keys() != {"uri"} or type(args["uri"]) is not str:
                return invalid
            if args["uri"] != URI:
                return _fail(key, -32002, "Resource not found")
            result = {"contents": [{"uri": URI, "mimeType": MIME, "text": self.text}]}
        elif args:
            return invalid
        elif method == "resources/list":
            result = {
                "resources": [
                    {"uri": URI, "mimeType": MIME, "name": "Public price observations"}
                ]
            }
        else:
            result = {"resourceTemplates": []}
        return {"jsonrpc": "2.0", "id": key, "result": result}


def serve(session, stream, out):
    while raw := stream.readline(LINE_LIMIT + 1):
        terminal = len(raw) > LINE_LIMIT or not raw.endswith(b"\n")
        try:
            _need(not terminal)
            result = session.handle(_decode(raw))
        except (ValueError, RecursionError):
            result = _fail(None, -32700, "Parse error")
        if result is not None:
            out.write(_encode(result) + b"\n")
            out.flush()
        if terminal:
            return


def main():
    try:
        _need(len(sys.argv) == 2)
        serve(Session(sys.argv[1]), sys.stdin.buffer, sys.stdout.buffer)
    except (ValueError, OSError, OverflowError):
        print("hold", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
