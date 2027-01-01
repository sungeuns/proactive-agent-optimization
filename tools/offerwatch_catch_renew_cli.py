"""Offline examples for the first discount after an observed public regular price."""

import sys
from copy import deepcopy

from tools import offerwatch_catch_fare_cli as fixtures
from tools import offerwatch_catch_notice_cli as inputs
from tools import offerwatch_catch_renew as renew
from tools import offerwatch_catch_seen_cli as original

echo, w, need = renew.echo, renew.w, renew.need
COMMANDS = ("renew-example", "renew-plan", "renew-demo")


def _read(approved, products, start):
    """Exercise the host's request pairing entirely in memory."""
    now = start

    def fetch(path, headers, _deadline):
        nonlocal now
        rows = deepcopy(products)
        for row in rows:
            row["extensions"]["offerwatch_echo"] = {"check": headers[echo.HEADER]}
        now += 80
        return echo.Response(
            "lab", path, 200, "private, no-store", None, w.encode(rows).encode()
        )

    read = renew.read(
        store="lab",
        approved=approved,
        fetch=fetch,
        consent=lambda: True,
        clock=lambda: now,
        until_ms=20000,
    )
    need(read is not None)
    return read


def _fixture():
    sample, _ = fixtures._sample(96000, 96000, known=True)
    for row in sample["products"]:
        row["prices"].update(price="95000", sale_price="95000")
        entry = sample["entries"][row["sku"]]
        entry["bill"].update(unit=95000, total=99000, checked_ms=5400)
        entry["verified"]["total"] = 99000
    return sample


def example(*, middle=True):
    sample = _fixture()
    group = sample["approved"]
    snapshot = None
    history = [
        (1500, {"WX-1", "WX-2", "WX-5", "WX-6"}),
        (2100, {"WX-1", "WX-2", "WX-5"}),
    ]
    if middle:
        history.append((3100, {"WX-1", "WX-2", "WX-4"}))
    for start, regular in history:
        rows = deepcopy(sample["products"])
        for row in rows:
            if row["sku"] in regular:
                row["on_sale"] = False
                row["prices"].update(price="120000", sale_price="")
                row["extensions"] = {}
        previous = _read(group, rows, start)
        snapshot = renew.observe(
            previous,
            store="lab",
            origin_current=True,
            now_ms=previous.observed_ms,
            previous=snapshot,
        )

    # WX-3 never left the sale. WX-4 briefly returned to full price.
    for row in sample["products"]:
        name = row["sku"]
        ext = row["extensions"]
        if name in ("WX-1", "WX-3"):
            ext["offerwatch_notice"]["start"] = 4
        if name in snapshot["regular"]:
            ext[renew.EXT] = snapshot["regular"][name]
    return {
        "approved": group,
        "products": sample["products"],
        "watches": {
            sku: {
                "registered_ms": 2000,
                "cap": 100000,
                "last_shown_ms": 2900 if sku == "WX-5" else None,
            }
            for sku in group
        },
        "requested_ms": 5100,
        "now_ms": 5250,
        "consent": True,
        "kr_single": True,
        "limit": 6,
    }


def demo():
    data = example()
    group, products = data["approved"], data["products"]
    options = {key: data[key] for key in ("watches", "consent", "kr_single", "limit")}
    context = options | {"store": "lab", "origin_current": True}
    first = _read(group, products, data["requested_ms"])
    plan = renew.select(first, **context, now_ms=data["now_ms"])
    need(plan == renew.plan(**data))
    fixture = _fixture()
    entries = {sku: fixture["entries"][sku] for sku in plan["check"]}
    last = _read(group, products, 5500)
    states = renew.review(first, last, entries=entries, **context, now_ms=5650)
    need(states.keys() == entries.keys())
    need(all(row["status"] == "matched" for row in states.values()))
    return {
        "simulation": True,
        "start_date_only": [
            p["sku"]
            for p in products
            if p["extensions"]["offerwatch_notice"]["start"] * 1000
            > data["watches"][p["sku"]]["registered_ms"]
        ],
        "missing_middle": renew.plan(**example(middle=False))["check"],
        "plan": plan,
        "matched_totals": {sku: row["total"] for sku, row in states.items()},
        "sent": 0,
        "orders": 0,
    }


def execute(args):
    if args == ["renew-demo"]:
        return demo()
    if args == ["renew-example"]:
        return example()
    need(args == ["renew-plan"])
    return renew.plan(**inputs.read(sys.stdin.buffer.read(inputs.LIMIT + 1)))


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:
        return original.main()
    try:
        print(w.encode(execute(sys.argv[1:])))
        return 0
    except (KeyError, TypeError, ValueError, RecursionError, OverflowError, OSError):
        print(w.encode({"status": "hold"}))
        return 2
