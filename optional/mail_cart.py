"""Revisit a hidden cart contribution using local amounts and uncertain merchant rules."""

import argparse
import json
from collections import Counter
from functools import lru_cache

from pao.core import require
from tools.price_bands import MAX, solve

from . import mail_bands as base
from . import mail_history as history

RESULT = base.RESULT.with_name("mail-cart.json")
MODES = ("empty", "local", "late", "possible")


@lru_cache(maxsize=20000)
def bands(cap, additional):
    return solve(
        {
            "first": 1,
            "last": MAX,
            "cap": cap,
            "before_coupon": None,
            "minimum": 1000,
            "fee": 200,
            "coupon": {"bps": 1000},
            "choice": "required",
            "other_eligible": additional,
        }
    )["candidate_bands"]


def replay(line):
    cap = history.total(line[0], "after", "required") * 95 // 100
    answer = {}
    checks = Counter()
    first = None
    for day, p in enumerate(line[1:], 15):
        if not p:
            continue
        extra = {
            "empty": 0,
            "local": 200 * int(day >= 23),
            "late": 200 * int(day >= 24),
            "possible": 200,
        }
        trigger = [
            k
            for k, x in extra.items()
            if k not in answer and any(lo <= p <= hi for lo, hi in bands(cap, x))
        ]
        valid = history.total(p, history.regime("cart", day), "required") <= cap
        if valid and first is None:
            first = day
        for k in trigger:
            checks[k] += 1
            if valid:
                answer[k] = day
    return checks, answer, first


def measure():
    out = {}
    for month, digest in base.MONTHS.items():
        paths, _ = history.panel(month, digest)
        rows = {k: Counter(checks=0, found=0, first=0) for k in MODES}
        for line, n in paths.items():
            cost, answer, first = replay(line)
            for k, r in rows.items():
                r["checks"] += n * cost[k]
                if k in answer:
                    r["found"] += n
                    r["first"] += n * (answer[k] == first)
        out[month] = rows
    return out


def verify(data):
    reference = json.loads(base.RESULT.read_bytes())
    require(set(data) == set(reference))
    for month, rows in data.items():
        arms = reference[month]["cases"]["cart"]
        eligible = arms["known"]["found"]
        require(set(rows) == set(MODES) and rows["empty"] == arms["both"])
        for key in rows:
            row = rows[key]
            require(0 <= row["first"] <= row["found"] <= eligible)
            require(row["found"] <= row["checks"] <= reference[month]["enrolled"] * 16)
            if key in {"local", "possible"}:
                require(row["first"] == eligible)
        require(
            rows["local"]["checks"]
            <= rows["possible"]["checks"]
            <= arms["possible"]["checks"]
        )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    cli.add_argument("--replay", action="store_true")
    a = cli.parse_args()
    obj = measure() if a.replay or a.measure else json.loads(RESULT.read_bytes())
    verify(obj)
    raw = history.canonical(obj)
    if a.measure:
        with RESULT.open("xb") as f:
            f.write(raw)
    require(raw == RESULT.read_bytes())
    print(json.dumps(obj))
