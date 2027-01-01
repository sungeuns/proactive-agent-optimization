"""Last local review using an authenticated item deadline. This module never sends."""

import argparse
import json
import sys

if __package__:
    from . import offerwatch_renew_firstwake as pulse
elif __file__.endswith("offerwatch_renew_firstwake_guard.py"):
    import offerwatch_renew_firstwake as pulse
else:
    import Pulse as pulse

need = pulse.need


def review(watch, reply, deadline, now, reserve_ms):
    """Deadline is exclusive. A caller must hide the card at the returned boundary."""
    need(type(reserve_ms) is int and 0 <= reserve_ms <= 60000)
    if deadline is None or pulse.transition(watch, reply, now) != "candidate":
        return {"action": "hold"}
    need(
        type(deadline) is dict
        and set(deadline) == {"store", "sku", "price", "currency", "until_ms"}
    )
    need(type(deadline["until_ms"]) is int and 0 < deadline["until_ms"] < 10**13)
    need(type(deadline["price"]) is int)
    if any(deadline[k] != reply[k] for k in ("store", "sku", "price", "currency")):
        return {"action": "hold"}
    end = min(deadline["until_ms"], reply["expires"], reply["checked"] + 30000)
    if now + reserve_ms >= end:
        return {"action": "hold"}
    return {"action": "candidate", "before_ms": end}


def demo():
    t = 1900000000000
    watch = {
        "store": "trial",
        "sku": "item",
        "enabled": True,
        "limit": 100000,
        "prior": 105000,
    }
    reply = {
        "store": "trial",
        "sku": "item",
        "currency": "KRW",
        "price": 95000,
        "fee": 5000,
        "total": 100000,
        "stock": True,
        "quantity": 1,
        "errors": [],
        "checked": t,
        "expires": t + 1000,
    }
    deadline = {k: reply[k] for k in ("store", "sku", "currency", "price")} | {
        "until_ms": t + 400
    }
    sample = {"watch": watch, "reply": reply, "deadline": deadline, "reserve_ms": 100}
    return [
        {"input": sample, "now": n, "output": review(**sample, now=n)}
        for n in (t, t + 300, t + 401)
    ]


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("command", choices=("demo", "review"))
    cmd = args.parse_args().command
    try:
        if cmd == "demo":
            result = demo()
        else:
            data = sys.stdin.buffer.read(65537)
            need(0 < len(data) <= 65536)
            task = json.loads(
                data.decode("utf-8-sig"), object_pairs_hook=pulse.plan.terms.unique
            )
            result = review(**task, now=pulse.millis())
        print(json.dumps(result))
    except (ValueError, KeyError, TypeError, RecursionError, OverflowError):
        print(json.dumps({"action": "hold"}))
        raise SystemExit(1)


if __name__ == "__main__":
    main()
