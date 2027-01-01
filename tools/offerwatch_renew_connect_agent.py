"""One pre-authorized seller file and one device watch file. Export anonymous review hints only."""

import hashlib
import json
import os
import stat
import time
from pathlib import Path

from . import offerwatch_catch_origin_mcp as origin
from . import offerwatch_renew_connect as source

need = source.need
ERRORS = origin.ERRORS + (KeyError, IndexError, RecursionError)
MAX_WATCH = 1000
TOOL = "offerwatch_status"
DESCRIPTOR = {
    "name": TOOL,
    "description": "Read local sale windows. Each review is [one-based private slot, event key, exclusive deadline in Unix seconds]. Verify a fresh authorized cart and consent before showing anything. Never purchase. A hold or stopped state clears pending offers.",
    "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    "annotations": {
        "readOnlyHint": True,
        "destructiveHint": False,
        "openWorldHint": False,
        "idempotentHint": True,
    },
}


def encode(obj):
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=True, allow_nan=False)


def now():
    return time.time_ns() // 1000000000


def private(raw):
    need(type(raw) is bytes and 0 < len(raw) <= 131072)
    doc = json.loads(
        raw.decode("utf-8-sig"),
        object_pairs_hook=source.unique,
        parse_constant=source.bad,
    )
    need(type(doc) is dict and set(doc) == {"until", "items"})
    until = doc["until"]
    if type(until) is str:
        until = source.instant(until)
    need(type(until) is int and 0 < until <= 4102444800)
    items = doc["items"]
    need(type(items) is list and len(items) <= MAX_WATCH)
    seen = set()
    for pair in items:
        need(type(pair) is list and len(pair) == 2)
        sku, budget = pair
        need(type(sku) is str and source.ID.fullmatch(sku) and sku.lower() not in seen)
        need(type(budget) is int and 0 < budget < 10**12)
        seen.add(sku.lower())
    return until, items


def applicable(row, limit):
    if row is None:
        return False
    _, sale, start, end, stock, fee = row
    return (
        start is not None
        and end is not None
        and sale is not None
        and stock == "in_stock"
        and sale + fee <= limit
    )


def event_id(sku, row):
    # One identifier per product and published start in this seller's namespace.
    return hashlib.sha256(encode([sku, row[2]]).encode()).hexdigest()[:32]


def status(products, settings, t):
    until, items = settings
    if not items or until <= t:
        return {"state": "stopped", "review": [], "next": None}
    review = []
    changes = []
    wake = until
    for idx, (sku, limit) in enumerate(items, 1):
        row = products.get(sku)
        if not applicable(row, limit):
            continue
        end = min(until, row[3])
        if row[2] >= end or end <= t:
            continue
        if t < row[2]:
            wake = min(wake, row[2])
            continue
        review.append([idx, event_id(sku, row), end])
        changes.append([idx, row])
        wake = min(wake, end)
    return {
        "state": "watching",
        "review": review,
        "next": wake,
        "edition": hashlib.sha256(encode(changes).encode()).hexdigest()[:24],
    }


def checked(path, maximum):
    info = path.lstat()
    need(
        stat.S_ISREG(info.st_mode)
        and info.st_nlink == 1
        and 0 < info.st_size <= maximum
    )
    return origin.signature(info)


def stable(path, maximum):
    need(path.is_absolute() and path.resolve(strict=True) == path)
    before = checked(path, maximum)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        need(origin.signature(os.fstat(fd)) == before)
        with os.fdopen(fd, "rb", closefd=False) as file:
            raw = file.read(before[2] + 1)
        need(
            len(raw) == before[2]
            and origin.signature(os.fstat(fd)) == checked(path, maximum) == before
        )
    finally:
        os.close(fd)
    return raw, before


class Local:
    """Keep a parsed snapshot until a file, an eligible time, or consent changes."""

    def __init__(self, source_path, private_path, clock=now):
        self.seller = Path(source_path).absolute()
        self.owner = Path(private_path).absolute()
        need(self.seller != self.owner)
        self.clock = clock
        self.stamp = self.cache = self.snapshot = None
        self.last = 0
        self.at = 0
        self.loads = 0
        self.evaluations = 0
        self.fault = None

    def signatures(self):
        return checked(self.seller, source.MAX_BYTES), checked(self.owner, 131072)

    def read(self):
        marker = None
        try:
            t = self.clock()
            need(t >= self.last)
            self.last = t
            marker = self.signatures()
            if self.fault is not None and self.fault == marker:
                raise ValueError("bad snapshot")
            changed = marker != self.stamp
            if changed:
                raw, x = stable(self.seller, source.MAX_BYTES)
                local, y = stable(self.owner, 131072)
                if (x, y) != marker:
                    raise OSError("changed")
                self.loads += 1
                products, _ = source.inspect(raw)
                self.cache = (products, private(local))
                self.stamp = marker
            t = self.clock()
            need(t >= self.last)
            if (
                changed
                or self.snapshot is None
                or self.snapshot["state"] == "hold"
                or (self.snapshot["next"] is not None and self.snapshot["next"] <= t)
            ):
                self.evaluations += 1
                info = status(*self.cache, t)
                after = self.clock()
                need(after >= t and (info["next"] is None or after < info["next"]))
                if marker != self.signatures():
                    raise OSError("changed")
                self.last = after
            else:
                info = self.snapshot
                if marker != self.signatures():
                    raise OSError("changed")
                self.last = t
            self.fault = None
        except ERRORS as e:
            if (
                marker
                and isinstance(e, (ValueError, TypeError, KeyError, RecursionError))
                and self.stamp != marker
            ):
                self.fault = marker
            self.stamp = self.cache = None
            info = {"state": "hold", "review": [], "next": None}
        if info != self.snapshot:
            self.at += 1
            self.snapshot = info
            self.text = encode(info)
        return self.text


class Session(origin.Session):
    def __init__(self, source_path, private_path, clock=now):
        self.local = Local(source_path, private_path, clock)
        super().__init__(source_path)

    def read(self):
        result = self.local.read()
        self.at = self.local.at
        return result

    def updates(self):
        if not self.listeners:
            return []
        self.read()
        result = []
        for key, prior in self.listeners.items():
            if prior != self.at:
                self.listeners[key] = self.at
                result.append(
                    origin.notice(
                        "notifications/resources/updated", key, uri=origin.URI
                    )
                )
        return result

    def handle(self, request):
        method = request.get("method") if type(request) is dict else None
        if method in ("tools/list", "tools/call"):
            # Reuse the same protocol checks and response metadata as resources.
            params = request.get("params", {})
            if type(params) is not dict:
                return super().handle(request)
            probe = request | {
                "method": "resources/templates/list",
                "params": {k: v for k, v in params.items() if k == "_meta"},
            }
            result = super().handle(probe)
            if result is None or "result" not in result:
                return result
            body = result["result"]
            del body["resourceTemplates"]
            args = {k: v for k, v in params.items() if k != "_meta"}
            if method == "tools/list" and not args:
                body["tools"] = [DESCRIPTOR]
            elif method == "tools/call" and args in (
                {"name": TOOL},
                {"name": TOOL, "arguments": {}},
            ):
                body.update(
                    content=[{"type": "text", "text": self.read()}], isError=False
                )
            else:
                return origin.error(
                    request["id"], -32602, "This tool accepts no inputs"
                )
            return result
        result = super().handle(request)
        if result and "result" in result:
            body = result["result"]
            if "capabilities" in body:
                body["capabilities"] = body["capabilities"] | {"tools": {}}
            if "resources" in body:
                body["resources"] = [
                    origin.RESOURCE | {"name": "Private sale review times"}
                ]
        return result
