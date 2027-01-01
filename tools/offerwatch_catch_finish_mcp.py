"""Read a single operator-selected Pages-1 journal over local MCP stdio."""

import json
import os
import stat
import sys
from pathlib import Path

from tools import offerwatch_catch_follow as follow
from tools.lantern_latch_pulse_gap_window_overlap_run import (
    LIMIT,
    SERIES,
    decode,
    encode,
    name,
    need,
    positive,
)

VERSION = "2025-11-25"
LATEST = "offerwatch://local/latest"
JOURNAL = "offerwatch://local/journal"
RESOURCES = (
    {"uri": LATEST, "name": "Public journal metadata", "mimeType": "application/json"},
    {
        "uri": JOURNAL,
        "name": "Public price observations",
        "mimeType": "application/x-ndjson",
    },
)
LINE_LIMIT = 65536
ERRORS = (ValueError, TypeError, OSError, RecursionError, OverflowError)


def metadata(raw, series):
    """Check every row and the exact byte representation, including the final LF."""
    name(series, SERIES)
    need(type(raw) is bytes and 0 < len(raw) <= follow.MAX_FILE and raw.endswith(b"\n"))
    start = raw.rfind(b"\n", 0, -1) + 1
    need(0 < len(raw) - start - 1 <= LIMIT)
    last = decode(raw[start:-1])
    need(type(last) is list and len(last) == 5)
    end = last[3]
    positive(end)
    count = sum(1 for _ in follow.journal(raw, series, end))
    return {
        "series": series,
        "end": end,
        "lines": count,
        "bytes": len(raw),
        "sha256": follow.stamp(raw),
    }


def validate(card, journal, series):
    """Optional client check. Both arguments are MCP text contents."""
    need(type(card) is str and len(card) <= 256)
    need(type(journal) is str and len(journal) <= follow.MAX_FILE)
    expected = metadata(journal.encode("ascii"), series)
    need(encode(expected) == card.encode("ascii"))
    return expected


def load(path):
    """Reopen only the fixed local path, in a directory controlled by the seller."""
    need(hasattr(os, "O_NOFOLLOW") and hasattr(os, "O_NONBLOCK"))
    need(path.resolve() == path)
    before = path.lstat()
    need(stat.S_ISREG(before.st_mode) and 0 < before.st_size <= follow.MAX_FILE)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        need(os.path.samestat(before, os.fstat(fd)))
        with os.fdopen(fd, "rb", closefd=False) as src:
            raw = src.read(before.st_size + 1)
        after = os.fstat(fd)
        need(len(raw) == before.st_size == after.st_size)
        need(
            before.st_mtime_ns == after.st_mtime_ns
            and before.st_ctime_ns == after.st_ctime_ns
        )
        need(os.path.samestat(after, path.lstat()))
    finally:
        os.close(fd)
    return raw


def error(key, code, message):
    return {"jsonrpc": "2.0", "id": key, "error": {"code": code, "message": message}}


class Session:
    """The append-only high water mark lasts exactly one stdio session."""

    def __init__(self, series, path):
        name(series, SERIES)
        self.series = series
        self.path = Path(path).absolute()
        self.seen = self.announced = metadata(load(self.path), series)
        self.phase = "new"

    def read(self, uri):
        raw = load(self.path)
        n = self.seen["bytes"]
        need(len(raw) >= n and follow.stamp(memoryview(raw)[:n]) == self.seen["sha256"])
        if len(raw) > n:
            self.seen = metadata(raw, self.series)
        if uri == LATEST:
            self.announced = self.seen
            return encode(self.seen).decode("ascii")
        # The host must refresh metadata if the source changed between reads.
        need(uri == JOURNAL and self.announced == self.seen)
        return raw.decode("ascii")

    def handle(self, msg):
        if (
            type(msg) is not dict
            or msg.get("jsonrpc") != "2.0"
            or type(msg.get("method")) is not str
            or msg.keys() - {"jsonrpc", "id", "method", "params"}
        ):
            return error(None, -32600, "Invalid request")
        method, params = msg["method"], msg.get("params", {})
        if "id" not in msg:
            if (
                method == "notifications/initialized"
                and self.phase == "starting"
                and params in ({}, {"_meta": {}})
            ):
                self.phase = "ready"
            return None
        key = msg["id"]
        if type(key) not in (int, str):
            return error(None, -32600, "Invalid request")
        invalid = error(key, -32602, "Invalid params")
        if type(params) is not dict or params.get("_meta", {}) != {}:
            return invalid
        args = {k: v for k, v in params.items() if k != "_meta"}
        if method == "initialize":
            info = args.get("clientInfo")
            if (
                self.phase != "new"
                or args.keys() != {"protocolVersion", "clientInfo", "capabilities"}
                or type(args["protocolVersion"]) is not str
                or type(args["capabilities"]) is not dict
                or type(info) is not dict
                or not all(type(info.get(k)) is str for k in ("name", "version"))
            ):
                return invalid
            self.phase = "starting"
            result = {
                "protocolVersion": VERSION,
                "capabilities": {"resources": {}},
                "serverInfo": {"name": "offerwatch-pages", "version": "0.1.0"},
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
            return error(key, -32601, "Method not found")
        elif self.phase != "ready":
            return error(key, -32002, "Not initialized")
        elif method == "resources/read":
            if args.keys() != {"uri"} or type(args["uri"]) is not str:
                return invalid
            uri = args["uri"]
            resource = next((r for r in RESOURCES if r["uri"] == uri), None)
            if resource is None:
                return error(key, -32002, "Resource not found")
            try:
                text = self.read(uri)
            except ERRORS:
                return error(key, -32001, "Refresh public metadata")
            result = {
                "contents": [
                    {"uri": uri, "mimeType": resource["mimeType"], "text": text}
                ]
            }
        elif args:
            return invalid
        elif method == "resources/list":
            result = {"resources": [r.copy() for r in RESOURCES]}
        else:
            result = {"resourceTemplates": []}
        return {"jsonrpc": "2.0", "id": key, "result": result}


def reject(_):
    raise ValueError("hold")


def unique(pairs):
    obj = dict(pairs)
    need(len(obj) == len(pairs))
    return obj


def serve(session, stream, out):
    while raw := stream.readline(LINE_LIMIT + 1):
        terminal = len(raw) > LINE_LIMIT or not raw.endswith(b"\n")
        try:
            need(not terminal)
            packet = json.loads(
                raw.decode("utf-8"),
                object_pairs_hook=unique,
                parse_constant=reject,
                parse_float=reject,
            )
            result = session.handle(packet)
        except (ValueError, RecursionError):
            result = error(None, -32700, "Parse error")
        if result is not None:
            out.write(encode(result) + b"\n")
            out.flush()
        if terminal:
            break


def run(args=None):
    try:
        args = sys.argv[1:] if args is None else args
        if len(args) == 3 and args[0] == "mcp":
            args = args[1:]
        series, path = args
        serve(Session(series, path), sys.stdin.buffer, sys.stdout.buffer)
    except ERRORS:
        print("hold", file=sys.stderr)
        raise SystemExit(2) from None


if __name__ == "__main__":
    run()
