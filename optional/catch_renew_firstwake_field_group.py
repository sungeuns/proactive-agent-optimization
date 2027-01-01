"""Group up to 64 local watches for one owner and store by their actual due time.

Input is an array of Wake.py next or review inputs. Keep the index map private.
Use a different invocation per owner. A review output is valid only until before_ms.
"""

import argparse
import json
import sys
import time

if __package__:
    from . import catch_renew_firstwake_field_wake as wake
else:
    import Wake as wake

need = wake.need
LIMIT = 2**20


def clock():
    return time.time_ns() // 1_000_000


def decide(operation, items):
    need(
        operation in ("next", "review")
        and type(items) is list
        and 1 <= len(items) <= 64
    )
    need(all(type(d) is dict for d in items))
    first = items[0]
    need(len({d["watch"]["sku"] for d in items}) == len(items))
    for d in items:
        need(d["kind"] == first["kind"] and d["calendar"] == first["calendar"])
        need(("now_ms" in d) == ("now_ms" in first))
        if "now_ms" in d:
            need(wake.millis(d["now_ms"]) == first["now_ms"])
    results = [wake.decide(operation, d) for d in items]
    end = first.get("now_ms", clock())
    if operation == "review":
        return [
            {"action": "hold", "reason": "stale"}
            if r["action"] == "candidate" and end >= r["before_ms"]
            else r
            for r in results
        ]
    groups = {}
    out = {"groups": [], "check": [], "hold": []}
    for i, r in enumerate(results):
        if r["action"] == "schedule":
            if r["at_ms"] <= end:
                # A boundary passed during this batch. Ask for a fresh check.
                out["check"].append(i)
            else:
                groups.setdefault(r["at_ms"], []).append(i)
        elif r["action"] == "check" and end >= r["before_ms"]:
            out["hold"].append(i)
        else:
            out[r["action"]].append(i)
    out["groups"] = [
        {"at_ms": at, "indexes": indexes} for at, indexes in sorted(groups.items())
    ]
    return out


def demo():
    a, _, b, c = wake.demo()
    first = a["input"]
    other = first["watch"] | {"sku": "second"}
    bad = c["input"]
    return {
        "next": decide("next", [first, first | {"watch": other}]),
        "review": decide(
            "review",
            [
                b["input"],
                bad | {"watch": other, "quote": bad["quote"] | {"sku": "second"}},
            ],
        ),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("demo", "next", "review"))
    op = parser.parse_args().operation
    try:
        if op == "demo":
            out = demo()
        else:
            raw = sys.stdin.buffer.read(LIMIT + 1)
            need(len(raw) <= LIMIT)
            items = json.loads(
                raw.decode("utf-8-sig"), object_pairs_hook=wake.app.terms.unique
            )
            out = decide(op, items)
        print(json.dumps(out, ensure_ascii=False))
    except (KeyError, TypeError, ValueError, RecursionError, OverflowError, OSError):
        print(json.dumps({"action": "hold", "reason": "invalid"}))
        raise SystemExit(1)


if __name__ == "__main__":
    main()
