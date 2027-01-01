"""One host-pinned public estimate. No agent budget, database, or checkout."""

import os
import stat
import sys
from pathlib import Path

from tools import offerwatch_catch_beacon as beacon

ledger, need = beacon.ledger, beacon.need
VERSION = "2025-11-25"
LIMIT = 16384
ERRORS = (
    ValueError,
    OSError,
    TypeError,
    KeyError,
    RecursionError,
    OverflowError,
    RuntimeError,
)
TOOL = {
    "name": "offerwatch_preview",
    "description": "Estimate a host-selected public KRW total including shipping. Never a verified cart or authority to notify.",
    "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    "annotations": {
        "readOnlyHint": True,
        "destructiveHint": False,
        "openWorldHint": False,
        "idempotentHint": True,
    },
}


def load(path):
    # Follow the same local-only file boundary as offerwatch_catch_finish_mcp.
    need(
        hasattr(os, "O_NOFOLLOW")
        and hasattr(os, "O_NONBLOCK")
        and path.resolve(strict=True) == path
    )
    first = path.lstat()
    need(
        stat.S_ISREG(first.st_mode)
        and first.st_nlink == 1
        and 0 < first.st_size <= LIMIT
    )
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        need(os.path.samestat(first, os.fstat(fd)))
        raw = os.read(fd, first.st_size + 1)
        last = os.fstat(fd)
        need(
            len(raw) == first.st_size == last.st_size
            and first.st_ctime_ns == last.st_ctime_ns
        )
        need(os.path.samestat(last, path.lstat()))
    finally:
        os.close(fd)
    return ledger.read(raw)


def snapshot(head_path, offer_path):
    current = load(head_path)
    offer = load(offer_path)
    beacon.validate(offer)
    # JSON comparison distinguishes true from 1.
    need(
        ledger.encode(current)
        == ledger.encode(beacon.head(offer))
        == ledger.encode(load(head_path))
    )
    return offer


def error(key, code, text):
    return {"jsonrpc": "2.0", "id": key, "error": {"code": code, "message": text}}


class Session:
    def __init__(self, head_path, offer_path, qty):
        need(qty in ("1", "2", "3", "4"))
        self.qty = int(qty)
        self.paths = Path(head_path).absolute(), Path(offer_path).absolute()
        self.pinned = snapshot(*self.paths)
        self.started = beacon.now()
        self.phase = "new"

    def preview(self):
        try:
            current = snapshot(*self.paths)
            need(ledger.encode(current) == ledger.encode(self.pinned))
            total = beacon.estimate(current, self.qty)
            need(
                total is not None
                and self.started <= beacon.now() < current["end_ms"] - ledger.DWELL
            )
            summary = {
                "estimated_krw": total,
                "quantity": self.qty,
                "revision": current["revision"],
                "checkout_verified": False,
            }
            return {
                "content": [{"type": "text", "text": ledger.encode(summary)}],
                "structuredContent": summary,
                "isError": False,
            }
        except ERRORS:
            return {
                "content": [{"type": "text", "text": "Preview unavailable"}],
                "isError": True,
            }

    def handle(self, msg):
        if (
            msg.get("jsonrpc") != "2.0"
            or type(msg.get("method")) is not str
            or msg.keys() - {"jsonrpc", "id", "params", "method"}
        ):
            return error(None, -32600, "Invalid request")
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
        if type(key) not in (int, str):
            return error(None, -32600, "Invalid request")
        bad = error(key, -32602, "Invalid params")
        if type(args) is not dict or args.get("_meta", {}) != {}:
            return bad
        args = {k: v for k, v in args.items() if k != "_meta"}
        if method == "initialize":
            info = args.get("clientInfo")
            if (
                self.phase != "new"
                or args.keys() != {"clientInfo", "capabilities", "protocolVersion"}
                or type(args["protocolVersion"]) is not str
                or type(args["capabilities"]) is not dict
                or type(info) is not dict
                or not all(type(info.get(k)) is str for k in ("name", "version"))
            ):
                return bad
            self.phase = "starting"
            result = {
                "protocolVersion": VERSION,
                "serverInfo": {"name": "offerwatch-preview", "version": "0.1.0"},
                "capabilities": {"tools": {}},
            }
        elif method == "ping":
            if args:
                return bad
            result = {}
        elif method not in ("tools/list", "tools/call"):
            return error(key, -32601, "Method not found")
        elif self.phase != "ready":
            return error(key, -32002, "Not initialized")
        elif method == "tools/list":
            if args:
                return bad
            result = {"tools": [TOOL]}
        elif args in ({"name": TOOL["name"]}, {"name": TOOL["name"], "arguments": {}}):
            result = self.preview()
        else:
            return bad
        return {"jsonrpc": "2.0", "id": key, "result": result}


def serve(session, stream, out):
    while raw := stream.readline(LIMIT + 1):
        terminal = len(raw) > LIMIT or not raw.endswith(b"\n")
        try:
            need(not terminal)
            response = session.handle(ledger.read(raw))
        except ERRORS:
            response = error(None, -32700, "Parse error")
        if response is not None:
            out.write(ledger.encode(response).encode("ascii") + b"\n")
            out.flush()
        if terminal:
            break


def main(args):
    try:
        need(len(args) == 3)
        serve(Session(*args), sys.stdin.buffer, sys.stdout.buffer)
    except ERRORS:
        print("hold", file=sys.stderr)
        raise SystemExit(2) from None


if __name__ == "__main__":
    main(sys.argv[1:])
