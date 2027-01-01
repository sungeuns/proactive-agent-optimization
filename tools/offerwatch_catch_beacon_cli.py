"""Local agent protocol for a pre-authorized watch. Never reads a shop or sends a message."""

import sqlite3
import sys
import tempfile
from pathlib import Path

from tools import offerwatch_catch_beacon_retry as retry

b = retry.b
ledger = b.ledger
OPS = (*b.OPS, "start", "cancel", "status")


def example(until):
    scope = {
        "store": "demo",
        "channel": "web",
        "sku": "OW-LEDGER-01",
        "currency": "KRW",
    }
    policy = scope | {
        "consent": True,
        "qty": 1,
        "cap": 100000,
        "until_ms": until,
        "step": 0,
        "intent": "campaign",
    }
    item = scope | {
        "active": True,
        "revision": 1,
        "stock": True,
        "campaign": "R1",
        "code": "ow-ledger-a",
        "unit": 120000,
        "kind": "fixed_product",
        "amount": 25000,
        "minimum": 0,
        "limit": 0,
        "fee": 4000,
        "end_ms": until,
    }
    return policy, item


def demo():
    t = 1800000000000

    def clock():
        return t

    policy, offer = example(t + 60000)

    class Cart:
        def __init__(self):
            self.revision = 1
            self.calls = 0

        def offer(self):
            return (
                offer
                if self.revision == 1
                else offer | {"amount": 30000, "revision": 2}
            )

        def head(self):
            return b.head(self.offer())

        def cart(self, sku, qty, code):
            self.revision = 2
            self.calls += 1
            return {
                "sku": sku,
                "qty": qty,
                "code": code,
                "total": 94000,
                "checked_ms": t,
                "applied": True,
                "stock": True,
            }

    shop = Cart()
    with tempfile.TemporaryDirectory() as folder:
        db = Path(folder) / "demo.db"
        b.device(db, "start", policy, clock=clock)
        action = retry.check(db, shop, clock=clock)
        card = action["card"]
        b.need(
            card["total"] == 94000
            and card["revision"] == shop.revision
            and shop.calls == 2
        )
        b.need(retry.flow.begin(db, shop, card, clock=clock)["status"] == "ready")
        span = (t + 50, t + 3250)
        t += 3300
        receipts = [
            retry.flow.receipt(db, shop, card, span, clock=clock)["status"]
            for _ in range(2)
        ]
        b.need(receipts == ["confirmed", "spent"])
        b.need(retry.check(db, shop, clock=clock)["status"] == "repeat")
        b.need(b.device(db, "cancel", clock=clock)["status"] == "cancelled")
        return {
            "simulation": True,
            "original_krw": b.estimate(offer, 1),
            "latest_krw": card["total"],
            "cart_checks": shop.calls,
            "receipts": receipts,
            "watch": "cancelled",
        }


def dispatch(path, op, data):
    b.need(op in OPS)
    return b.device(path, op, data)


def emit(row):
    print(ledger.encode(row), flush=True)


ERRORS = (
    ValueError,
    TypeError,
    KeyError,
    OverflowError,
    RecursionError,
    sqlite3.Error,
    OSError,
)


def serve(path):
    while raw := sys.stdin.buffer.readline(16385):
        try:
            row = ledger.read(raw)
            b.fields(row, ("op", "data"))
            emit(dispatch(path, row["op"], row["data"]))
        except ERRORS:
            emit({"status": "hold"})
            if len(raw) > 16384:
                return 2
    return 0


def main(args=None):
    args = sys.argv[1:] if args is None else args
    try:
        if args == ["demo"]:
            emit(demo())
            return 0
        if args[:1] == ["mcp"]:
            from tools import offerwatch_catch_beacon_mcp as mcp

            return mcp.main(args[1:])
        if args[:1] == ["serve"] and len(args) == 2:
            return serve(args[1])
        b.need(len(args) == 2 and args[0] in OPS)
        op, path = args
        body = (
            None
            if op in ("cancel", "status")
            else ledger.read(sys.stdin.buffer.read(16385))
        )
        emit(dispatch(path, op, body))
        return 0
    except ERRORS:
        emit({"status": "hold"})
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
