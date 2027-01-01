"""CheckEnd offline queue examples. Only the in-memory demo supplies a transport."""

import sys

from tools import offerwatch_catch_echo_priority as priority
from tools import offerwatch_catch_echo_scan as scan
from tools import offerwatch_catch_fare_cli as original
from tools import offerwatch_catch_notice_cli as inputs

echo, w, need = scan.echo, scan.w, scan.need
COMMANDS = ("echo-demo", "echo-example", "echo-path", "echo-plan", "echo-priority")


def _products(inactive):
    sample, _ = original._sample(93000, 93000, known=True)
    for row in sample["products"]:
        if row["sku"] in inactive:
            row["on_sale"] = False
            row["prices"]["price"] = row["prices"]["regular_price"]
            row["prices"]["sale_price"] = ""
            row["extensions"] = {}
    return sample["products"]


def example():
    """A saved public group of six. Five items are watched on this device."""
    products = _products({"WX-6"})
    return {
        "approved": {r["sku"]: r["id"] for r in products},
        "products": products,
        "watches": ["WX-1", "WX-2", "WX-3", "WX-4", "WX-6"],
        "previous": ["WX-1", "WX-2", "WX-6"],
        "now_ms": 2300,
        "kr_single": True,
        "consent": True,
        "cap": 100000,
        "limit": 3,
    }


def demo():
    """Even the cached reply has the expected policy. Only the origin echoes this read."""
    data = example()
    old = _products({"WX-3", "WX-4"})
    prior = scan.plan(**(data | {"products": old, "previous": [], "limit": 100}))
    need(sorted(prior["check"]) == data["previous"])

    def reply(path, products):
        return echo.Response(
            "lab", path, 200, "private, no-store", None, w.encode(products).encode()
        )

    def cached(path, _headers, _deadline):
        return reply(path, old)

    def current(path, headers, _deadline):
        products = example()["products"]
        for product in products:
            product["extensions"]["offerwatch_echo"] = {"check": headers[echo.HEADER]}
        return reply(path, products)

    read = echo.read(
        store="lab",
        approved=data["approved"],
        fetch=cached,
        recover=current,
        consent=lambda: True,
        until_ms=3000,
        clock=lambda: data["now_ms"],
    )
    need(read is not None and read.attempts == 2)
    options = {k: v for k, v in data.items() if k not in ("approved", "products")}
    rebuilt = scan.rebuild(read, store="lab", origin_current=True, **options)
    restricted = scan.plan(**(data | {"watches": data["previous"]}))
    return {
        "simulation": True,
        "attempts": read.attempts,
        "previous": data["previous"],
        "previous_only": restricted["check"],
        "plan": rebuilt,
        "orders": 0,
        "sent": 0,
    }


def execute(args, source):
    if args == ["echo-demo"]:
        return demo()
    if args == ["echo-example"]:
        return example()
    need(len(args) == 1 and args[0] in ("echo-path", "echo-plan", "echo-priority"))
    data = inputs.read(source.read(inputs.LIMIT + 1))
    if args[0] == "echo-path":
        w.fields(data, "approved")
        return {"path": echo.path(data["approved"])}
    if args[0] == "echo-priority":
        return priority.choose(**data)
    # File input has no trusted request context and can only produce an advisory queue.
    return scan.plan(**data)


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:
        return original.main()
    try:
        print(w.encode(execute(sys.argv[1:], sys.stdin.buffer)))
        return 0
    except (KeyError, TypeError, ValueError, RecursionError, OverflowError, OSError):
        print(w.encode({"status": "hold"}))
        return 2
