"""Does first-return timing transfer to observed price drops outside the balanced lab?"""

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

from . import catch_renew_bank as bank
from .catch_renew_bank import digest, need

PLAN = bank.ROOT / "research/catch-renew-roundtrip-prices-plan.ko.md"
PLAN_HASH = "5d2ec7e60f38e7817ad745f4d8ee0105b044db705f749b767b736c9c00addf60"
OUT = bank.ROOT / "results/measured/catch-renew-roundtrip-prices.json"
PIN = "b7c95c5e7a3a7cb0b2b02684b37667241bba0ffc175e62caa80b41639ed0d142"
PERIODS = [f"{y}Q{q}" for y, q in bank.QUARTERS]
ARMS = ["first", "second", "learned", "prior"]
CATEGORIES = ["neither", "front", "back", "both", "single_no", "single_yes"]


def pairs(prices, mark, cap):
    earlier = last_seen = prices[mark]
    last_day = mark
    pending = None
    for d in range(mark + 1, len(prices)):
        x = prices[d]
        if x <= 0:
            continue
        if x < earlier:
            if x <= cap:
                if pending is None:
                    key = ",".join(
                        map(
                            str,
                            (
                                int(last_seen > cap),
                                (x > last_seen) - (x < last_seen),
                                x * 20 // cap,
                                int(d - last_day >= 7),
                            ),
                        )
                    )
                    pending = key, earlier > cap
                else:
                    yield pending[0], int(pending[1]) + 2 * int(earlier > cap)
                    pending = None
            last_day = d
            last_seen = x
        earlier = x
    if pending is not None:
        yield pending[0], 4 + int(pending[1])


def collect(panel):
    result = defaultdict(lambda: [0] * 6)
    watches = 0
    for prices in panel.values():
        n = len(prices)
        first = next((d for d, x in enumerate(prices) if x > 0), None)
        if first is None:
            continue
        cap = prices[first] * 95 // 100
        mark = next((i for i in range(first + 7, n, 7) if 0 < prices[i] <= cap), None)
        if mark is not None:
            watches += 1
            for key, cat in pairs(prices, mark, cap):
                result[key][cat] += 1
    return {"watches": watches, "cells": dict(result)}


def model(train):
    return sorted(k for k, v in train.items() if sum(v) >= 30 and v[2] > v[1] + v[5])


def score(cells, wait):
    groups = Counter()
    counts = {
        k: Counter({"requests": 0, "hits": 0, "off_target": 0, "one_return": 0})
        for k in ARMS
    }
    for k, row in cells.items():
        for category, n in enumerate(row):
            groups[CATEGORIES[category]] += n
            mask = category if category < 4 else category - 4
            second = 2 if category < 4 else 0
            choose = (1, second, second if k in wait else 1, mask & -mask)
            for arm, pick in zip(ARMS, choose, strict=True):
                r = counts[arm]
                if pick:
                    r["requests"] += n
                    if pick & mask:
                        r["hits"] += n
                        if category in (1, 2):
                            r["one_return"] += n
                    else:
                        r["off_target"] += n
    return {"groups": dict(groups), "arms": {k: dict(v) for k, v in counts.items()}}


def base():
    need(digest(PLAN) == PLAN_HASH and digest(bank.OUT) == bank.PIN)
    return json.loads(bank.OUT.read_bytes())["data"]


def quarter(cache, period):
    reference = base()[period]
    panel, _, meta, daily = bank.read(cache, int(period[:4]), int(period[-1]))
    need(meta == reference["meta"] and daily == reference["daily"])
    return collect(panel)


def prepare(parts):
    wait = model(parts[PERIODS[0]]["cells"])
    return {
        "plan": PLAN_HASH,
        "source": bank.PIN,
        "wait": wait,
        "data": {
            label: {**part, **score(part["cells"], wait)}
            for label, part in parts.items()
        },
    }


def audit(doc):
    reference = base()
    need(set(doc["data"]) == set(PERIODS))
    need(
        doc
        == prepare(
            {
                k: {"watches": part["watches"], "cells": part["cells"]}
                for k, part in doc["data"].items()
            }
        )
    )
    for label, part in doc["data"].items():
        c = reference[label]["counts"]
        need(c["watches"] == part["watches"])
        for cell in part["cells"].values():
            need(len(cell) == 6 and all(type(i) is int and i >= 0 for i in cell))
        g = part["groups"]
        a = part["arms"]
        need(c["episodes"] == g["front"] + g["back"] + 2 * g["both"] + g["single_yes"])
        need(a["first"]["requests"] == sum(g.values()))
        need(
            a["second"]["requests"]
            == sum(g.values()) - g["single_no"] - g["single_yes"]
        )
        need(a["prior"]["hits"] == a["prior"]["requests"] == c["episodes"] - g["both"])
        for r in a.values():
            need(
                r["hits"] <= a["prior"]["hits"]
                and r["requests"] == r["hits"] + r["off_target"]
            )


def verified():
    need(digest(OUT) == PIN)
    doc = json.loads(OUT.read_bytes())
    audit(doc)
    return doc


def summary(doc, periods):
    reference = base()
    rows = sum(sum(reference[p]["daily"]) for p in periods)
    v = defaultdict(lambda: [0] * 6)
    for p in periods:
        for k, cell in doc["data"][p]["cells"].items():
            v[k] = [x + y for x, y in zip(v[k], cell, strict=True)]
    return {
        "rows": rows,
        "episodes": sum(reference[p]["counts"]["episodes"] for p in periods),
        **score(v, doc["wait"]),
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--replay", action="store_true")
    p.add_argument("--cache", default=bank.CACHE, type=Path)
    args = p.parse_args()
    d = verified()
    if args.replay:
        for key in PERIODS:
            q = quarter(args.cache, key)
            need(all(v == d["data"][key][k] for k, v in q.items()))
    print(summary(d, PERIODS[1:]))


if __name__ == "__main__":
    main()
