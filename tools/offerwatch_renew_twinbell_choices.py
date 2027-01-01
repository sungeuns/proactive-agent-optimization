"""Publish allowed two-option quantities without raw counts. Local snapshots only."""

import json
import runpy
import sys
from pathlib import Path
from types import SimpleNamespace

if __package__:
    from . import offerwatch_renew_twinbell as rules
else:
    filename = (
        "compare.py"
        if Path(__file__).name == "choices.py"
        else "offerwatch_renew_twinbell.py"
    )
    rules = SimpleNamespace(**runpy.run_path(str(Path(__file__).with_name(filename))))

PAIRS = ("11", "12", "21", "22")
ALLOWED = ([], ["11"], ["11", "12"], ["11", "21"], ["11", "12", "21"], list(PAIRS))


def publish(data):
    # A merchant answers all four supported combinations for every follower.
    decisions = [
        rules.evaluate(data, int(p[0]), int(p[1]), 0, 5 * rules.MAX) for p in PAIRS
    ]
    known = decisions[0]["enough"] is not None
    supported = [p for p, d in zip(PAIRS, decisions, strict=True) if d["enough"]]
    rules.check(supported in ALLOWED)
    return {
        "skus": decisions[0]["skus"],
        "units": [i["unit"] for i in data["items"]],
        "allowed": supported if known else None,
    }


def choose(data, skus, a, b, fee, budget):
    rules.check(type(data) is dict and set(data) == {"skus", "units", "allowed"})
    rules.check(rules.skus(data["skus"]) == rules.skus(skus))
    rules.number(a, 1, 2)
    rules.number(b, 1, 2)
    rules.number(fee, 0, rules.MAX)
    rules.number(budget, 1, 5 * rules.MAX)
    allowed, units = data["allowed"], data["units"]
    if allowed is None:
        rules.check(units == [None, None])
        return {"total": None, "enough": None, "verdict": "review"}
    rules.check(allowed in ALLOWED and type(units) is list and len(units) == 2)
    total = (
        fee
        + a * rules.number(units[0], 1, rules.MAX)
        + b * rules.number(units[1], 1, rules.MAX)
    )
    enough = f"{a}{b}" in allowed
    return {
        "total": total,
        "enough": enough,
        "verdict": "short" if not enough else "over" if total > budget else "possible",
    }


def main(args):
    action, path, *request = args
    if path == "-":
        raw = sys.stdin.buffer.read(rules.LIMIT + 1)
    else:
        with open(path, "rb") as f:
            raw = f.read(rules.LIMIT + 1)
    data = rules.parse(raw)
    if action == "publish" and not request:
        return publish(data)
    rules.check(action == "choose" and len(request) == 6)
    return choose(data, request[:2], *map(rules.decimal, request[2:]))


if __name__ == "__main__":
    try:
        print(json.dumps(main(sys.argv[1:]), separators=(",", ":")))
    except (ValueError, OSError, RecursionError, OverflowError, TypeError):
        sys.exit("수량 조합 자료, 옵션 순서와 입력값을 확인하세요.")
