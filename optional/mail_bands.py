"""How much can an agent skip when it cannot rely on the discount basis?"""

import argparse
import json
from collections import Counter
from functools import lru_cache

from pao.core import require
from tools.price_bands import MAX, solve

from . import mail_history as old

RESULT = old.RESULT.with_name("mail-bands.json")
MONTHS = {
    "2026-07": old.MONTHS["2026-07"],
    "2026-08": "98b66ef52a0d7833270e4ae4a83a8b61bf0a011fc940226c27cb6bc3733860d2",
}
CASES = ("fixed", "switch", "brief", "cart")
NAMES = ("all", "possible", "fixed", "known", "late", "both", "three", "move")


@lru_cache(maxsize=20000)
def intervals(cap, rule):
    return solve(
        {
            "first": 1,
            "last": MAX,
            "coupon": {"bps": 1000},
            "fee": 0 if rule == "free" else 200,
            "minimum": 800 if rule == "credit" else 1000,
            "cap": cap,
            "before_coupon": None if rule == "both" else rule == "before",
            "choice": "required",
        }
    )["candidate_bands"]


@lru_cache(maxsize=500000)
def candidate(price, cap, rule):
    return any(low <= price <= high for low, high in intervals(cap, rule))


def walk(line, case):
    cap = old.total(line[0], "after", "required") * 95 // 100
    tried = Counter()
    won = {}
    prior = 0
    last_check = 0
    first = None
    for day, price in enumerate(line[1:], 15):
        if not price:
            prior = 0
            continue
        published = old.regime(case, day)
        both = candidate(price, cap, "both")
        changed = prior != price
        trigger = {
            "all": True,
            "possible": candidate(price, cap, "free"),
            "fixed": candidate(price, cap, "after"),
            "known": candidate(price, cap, published),
            "late": candidate(price, cap, old.regime(case, day - 1)),
            "both": both,
            "three": both and (changed or day - last_check >= 3),
            "move": both and changed,
        }
        prior = price
        if trigger["three"]:
            last_check = day
        live = old.total(price, published, "required") <= cap
        require(live == trigger["known"])
        for key, awake in trigger.items():
            if awake and key not in won:
                tried[key] += 1
                if live:
                    won[key] = day
        if live and first is None:
            first = day
    return first, tried, won


def play(lines, case):
    out = {key: Counter(checks=0, first=0, found=0) for key in NAMES}
    for line, mult in lines.items():
        first, tried, won = walk(line, case)
        for key, c in out.items():
            c["checks"] += tried[key] * mult
            if key in won:
                c["found"] += mult
                if first == won[key]:
                    c["first"] += mult
    return out


def measure():
    results = {}
    for month, checksum in MONTHS.items():
        lines, meta = old.panel(month, checksum)
        entries = {case: play(lines, case) for case in CASES}
        results[month] = meta | {"cases": entries}
        print(month, meta, flush=True)
    return results


def verify(results):
    require(set(results) == set(MONTHS))
    reference = json.loads(old.RESULT.read_bytes())["2026-07"]
    for month, report in results.items():
        require(report["sha256"] == MONTHS[month] and report["source_rows"] > 0)
        require(set(report["cases"]) == set(CASES))
        for case, arms in report["cases"].items():
            require(set(arms) == set(NAMES))
            eligible = arms["all"]["found"]
            if month == "2026-07":
                require(eligible == reference["cases"]["required-" + case]["eligible"])
            for key, row in arms.items():
                require(set(row) == {"checks", "first", "found"})
                require(
                    0 <= row["first"] <= row["found"] <= eligible <= report["enrolled"]
                )
                require(row["found"] <= row["checks"] <= report["enrolled"] * 16)
                if key in ("all", "possible", "known") or (
                    case != "cart" and key == "both"
                ):
                    require(row["first"] == eligible)
            require(arms["known"]["checks"] == eligible)
            if case != "cart":
                require(
                    arms["both"]["checks"]
                    <= arms["possible"]["checks"]
                    <= arms["all"]["checks"]
                )
            if case == "fixed":
                require(arms["fixed"] == arms["known"] == arms["late"])


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    cli.add_argument("--replay", action="store_true")
    a = cli.parse_args()
    obj = measure() if a.replay or a.measure else json.loads(RESULT.read_bytes())
    verify(obj)
    raw = old.canonical(obj)
    if a.measure:
        with RESULT.open("xb") as f:
            f.write(raw)
    require(raw == RESULT.read_bytes())
    for month, report in obj.items():
        for case, rows in report["cases"].items():
            print(
                month,
                case,
                *[
                    (k, rows[k]["checks"], rows[k]["first"], rows[k]["found"])
                    for k in NAMES
                ],
            )
