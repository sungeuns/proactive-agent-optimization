"""Audit the session-dependent fee boundary against actual isolated cart totals."""

import argparse
import json
from pathlib import Path

from . import catch_renew_finishline_native as base
from .catch_renew_shelfstart_woo import IDS, SKU, VERSIONS, check, digest, same

STEM = base.STEM + "-state"
PATH = base.ROOT / "results/measured" / (STEM + ".json")
PLAN = base.ROOT / "research" / (STEM + "-plan.ko.md")
LIVE = base.SOURCE.with_name("catch_renew_finishline_native_state_live.py")
PINS = {
    PATH: "091b34e2ac000ae3f1b6b03e8b22199a3c4247df47aaa3b20ac74162b24f3ea9",
    PLAN: "d273153b9f738eff1f0f02b896b15f0508a68ec755880daa8aa7a27828752efc",
    LIVE: "bb24ed9700d77ce0178345129fa3dd489e5d95e3dd121726301096db2ec21703",
}
RULES = ["control", "after-1", "first-1", "after-4", "first-4"]
ARMS = ["two", "reset", "split", "loop"]


def read():
    for path, pin in {**base.PINS, **PINS}.items():
        check(digest(path.read_bytes()) == pin, "changed fixture")
    return json.loads(PATH.read_bytes())


def costs(entry, skus):
    arm = entry["arm"]
    width = {"two": 1, "split": 4, "reset": 8, "loop": 8}[arm]
    check(len(entry["parts"]) * width == 8, "group coverage")
    totals = []
    for _, _, part in entry["parts"]:
        same(part["outer"], 207 if arm in ("split", "reset") else None, "envelope")
        rows = part["rows"]
        check(len(rows) == (width * 2 if width > 1 else 1), "result count")
        for j in range(width):
            k = skus[len(totals)]
            line = rows[2 * j]
            if width > 1:
                same(rows[2 * j + 1], {"cleared": True, "status": 200}, "clear")
            fee = line["costs"][2]
            check(type(fee) is int and fee in (0, 1), "fee")
            same(
                line,
                {
                    "status": 201,
                    "items": [[k, IDS[k], 1]],
                    "zone": "04524",
                    "costs": [96000, 4000, fee, 100000 + fee],
                },
                "single item",
            )
            totals.append(line["costs"][-1])
    return totals


def audit(doc):
    same(doc["versions"], VERSIONS, "runtime")
    same(doc["ids"], IDS, "ids")
    same(doc["state"]["counts"], [2, 2, 0], "drafts")
    same(
        doc["public"]["items"], {k: [IDS[k], 96000, True, True] for k in SKU}, "catalog"
    )
    same(doc["public"]["held"], dict.fromkeys(SKU, 0), "held")
    same(doc["public"]["rates"], base.SHIPPING, "rates")
    same(doc["end"], [0, 0, 0], "cleanup")
    start = doc["state"]["at"]
    wall = doc["public"]["at"]
    check(type(start) is type(wall) is int and 0 < start <= wall, "state clock")
    mono = 0
    expected = [(k, o) for k in RULES for o in (1, -1)]
    same([(s["rule"], s["order"]) for s in doc["scenes"]], expected, "rule order")
    result = {
        k: {a: {"exact": 0, "miss": 0, "wrong": 0, "false_assurance": 0} for a in ARMS}
        for k in RULES
    }
    for scene in doc["scenes"]:
        rule, order = scene["rule"], scene["order"]
        offset = RULES.index(rule) % 4
        same(
            [a["arm"] for a in scene["arms"]],
            (ARMS[offset:] + ARMS[:offset])[::order],
            "arm order",
        )
        totals = {}
        for entry in scene["arms"]:
            mono, wall = base.chronology(entry, mono, wall)
            totals[entry["arm"]] = costs(entry, SKU[::order])
        ref = totals["two"]
        same(ref, [100000 + int(rule.startswith("first"))] * 8, "fresh fees")
        for arm, values in totals.items():
            r = result[rule][arm]
            r["exact"] += sum(x == y for x, y in zip(values, ref, strict=True))
            r["wrong"] += sum(x <= 100000 < y for x, y in zip(values, ref, strict=True))
            r["miss"] += sum(y <= 100000 < x for x, y in zip(values, ref, strict=True))
            r["false_assurance"] += int(values[:2] == ref[:2] and values != ref)
    return result


def verify():
    return audit(read())


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--fresh", type=Path)
    opt = parser.parse_args()
    print(
        json.dumps(
            audit(json.loads(opt.fresh.read_bytes()) if opt.fresh else read()), indent=2
        )
    )
