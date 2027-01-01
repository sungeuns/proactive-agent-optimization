"""Choose one local timer or review a fresh private cart. Never send or order.

Run demo to see the JSON inputs. Only calendar and kind come from the shop.
The caller owns the clock, watch, last accepted plan, and authenticated cart.
On hold or invalid input disarm any outstanding job. Repeat next on revisions.
"""

import argparse
import json
import re
import sys
import time

if __package__:
    from tools import offerwatch_renew_firstplan as app
else:
    import Plan as app

need = app.need
CART_AGE_MS = 1000
PRIVATE = {"price", "prior", "limit", "coupon"}


def millis(value):
    need(type(value) is int and 0 < value < 10**13)
    return value


def decide(operation, data):
    """now_ms is a local test clock. Omit it for the real clock."""
    review = operation == "review"
    need(type(data) is dict and operation in ("next", "review"))
    required = {"kind", "calendar", "watch"}
    if review:
        required |= {"fired_ms", "quote"}
    need(required <= set(data) <= required | {"previous", "now_ms"})
    plan = app.read(data["calendar"], data["kind"])
    watch = data["watch"]
    need(
        type(watch) is dict
        and set(watch) == PRIVATE | {"store", "sku", "enabled", "until_ms"}
        and type(watch["enabled"]) is bool
        and type(watch["sku"]) is str
        and re.fullmatch(app.STORE, watch["sku"])
        and watch["store"] == plan["store"]
    )
    now = millis(data.get("now_ms", time.time_ns() // 1_000_000))
    instant = now // 1000
    stop = min(millis(watch["until_ms"]), plan["until"] * 1000)
    if not watch["enabled"] or now >= stop:
        return {"action": "hold", "reason": "inactive"}
    app.replace(data.get("previous"), plan, instant)
    private = {k: watch[k] for k in PRIVATE}
    checks = app.checks(plan, watch["store"], instant, [private])
    if not checks["check"]:
        if not review and checks["later"]:
            due = checks["later"][0]["at"] * 1000
            if due < stop:
                return {"action": "schedule", "at_ms": due}
        return {"action": "hold", "reason": "no_match"}
    stop = min(stop, checks["recheckBy"] * 1000)
    if not review:
        return {"action": "check", "before_ms": stop}

    fired = millis(data["fired_ms"])
    q = data["quote"]
    need(
        type(q) is dict
        and set(q)
        == {
            "store",
            "sku",
            "currency",
            "quantity",
            "stock",
            "total",
            "observed_ms",
            "expires_ms",
        }
        and type(q["stock"]) is bool
        and type(q["quantity"]) is int
        and type(q["total"]) is int
        and 0 <= q["total"] < 10**10
    )
    if (q["store"], q["sku"], q["currency"], q["quantity"]) != (
        watch["store"],
        watch["sku"],
        "KRW",
        1,
    ):
        return {"action": "hold", "reason": "different_cart"}
    seen = millis(q["observed_ms"])
    stop = min(stop, millis(q["expires_ms"]), seen + CART_AGE_MS)
    since = max(t for t in app.boundaries(plan) if t <= instant)
    if not (fired <= seen <= now < stop and since * 1000 <= seen):
        return {"action": "hold", "reason": "stale"}
    if not q["stock"] or q["total"] > watch["limit"]:
        return {"action": "hold", "reason": "cart"}
    return {"action": "candidate", "total": q["total"], "before_ms": stop}


def demo():
    t = 1900000000
    plan = {
        "store": "trial",
        "asof": t,
        "until": t + 90,
        "steps": [
            {
                "from": t,
                "freeFrom": 100000,
                "delivery": 5000,
                "coupon": 3000,
                "through": t + 59,
            }
        ],
    }
    watch = {
        "store": "trial",
        "sku": "item",
        "enabled": True,
        "until_ms": (t + 100) * 1000,
        "price": 100000,
        "prior": 102000,
        "limit": 100000,
        "coupon": True,
    }
    first = {
        "kind": "json",
        "calendar": app.render(plan, "json"),
        "watch": watch,
        "now_ms": t * 1000,
    }
    due = decide("next", first)["at_ms"]
    wake = first | {"now_ms": due}
    cart = {
        "store": "trial",
        "sku": "item",
        "currency": "KRW",
        "quantity": 1,
        "stock": True,
        "total": 100000,
        "observed_ms": due + 20,
        "expires_ms": due + 5000,
    }
    review = wake | {"now_ms": due + 25, "fired_ms": due, "quote": cart}
    return [
        {"operation": op, "input": data, "output": decide(op, data)}
        for op, data in [
            ("next", first),
            ("next", wake),
            ("review", review),
            ("review", review | {"quote": cart | {"total": 100001}}),
        ]
    ]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("demo", "next", "review"))
    args = parser.parse_args()
    try:
        if args.operation == "demo":
            out = demo()
        else:
            raw = sys.stdin.buffer.read(4 * app.LIMIT + 1)
            need(len(raw) <= 4 * app.LIMIT)
            data = json.loads(
                raw.decode("utf-8-sig"), object_pairs_hook=app.terms.unique
            )
            out = decide(args.operation, data)
        print(json.dumps(out, ensure_ascii=False))
    except (KeyError, TypeError, ValueError, RecursionError, OverflowError, OSError):
        print(json.dumps({"action": "hold", "reason": "invalid"}))
        raise SystemExit(1)


if __name__ == "__main__":
    main()
