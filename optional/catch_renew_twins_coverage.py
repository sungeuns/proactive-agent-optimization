"""Minimum qualifying totals with reusable endpoint fee IDs on the fixed Twins panels."""

import argparse
import gzip
import json
from hashlib import sha256
from itertools import product
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_twins_history as history
from .catch_renew_rival_asin import need

OUT = history.OUT.with_name("catch-renew-twins-coverage.json")
PIN = "50ad19cda37b5816062677e953ee3a5e54bcad8a122b63a1738664203837c131"
MODES = tuple(a + b for a, b in product("NREX", repeat=2)) + (
    "legacy",
    "free",
    "changedZero",
    "idFree",
    "idDollar",
    "idQuarter",
    "dollar",
    "quarter",
)
FIELDS = ("checks", "second", "checksA", "checksB", "hitA", "hitB")


def credit():
    return history.credit() | {
        "study": history.PIN,
        "sampler": sha256(Path(history.__file__).read_bytes()).hexdigest(),
        "note": "Same exact-minimum goal, simulated fee knowledge at two endpoints. No tokens, seller IDs or quotes retained.",
    }


def empty():
    return {
        "pairs": 0,
        "possible": 0,
        "equalStart": 0,
        "bothChanged": 0,
        "policies": {k: [0] * len(FIELDS) for k in MODES},
    }


def order(a, b, ta, tb, cap, memory_b):
    """Two lower bounds with exactness flags. Return check and winner masks."""
    x, known_a = a
    y, known_b = b
    if min(x, y) >= cap:
        return 0, 0
    b_first = y < x or (
        x == y and (known_b > known_a or (known_a == known_b and memory_b))
    )
    if b_first:
        if x < min(tb, cap):
            return 3, 1 if ta < min(tb, cap) else 2 if tb < cap else 0
        return 2, 2 if tb < cap else 0
    if y < min(ta, cap):
        return 3, 2 if tb < min(ta, cap) else 1 if ta < cap else 0
    return 1, 1 if ta < cap else 0


def bounds(q, now, unknown):
    item, fee = now
    raw = (item, False)
    total = (item + fee, True)
    same = fee == q[1]
    free = total if fee == 0 else (item + 1, False)
    dollar = (item + fee // 100 * 100, False)
    quarter = (item + fee // 25 * 25, False)
    return {
        "N": raw,
        "R": raw if unknown else total,
        "E": total if same else raw,
        "X": total,
        "free": free,
        "changedZero": total if same else (item + int(q[1] == 0), False),
        "idFree": total if same else free,
        "idDollar": total if same else dollar,
        "idQuarter": total if same else quarter,
        "dollar": dollar,
        "quarter": quarter,
    }


def review(out, start, now, revised, gaps):
    cap = sum(start[0])
    ta, tb = map(sum, now)
    out["pairs"] += 1
    out["equalStart"] += sum(start[1]) == cap
    out["bothChanged"] += start[0][1] != now[0][1] and start[1][1] != now[1][1]
    possible = min(ta, tb) < cap
    out["possible"] += possible
    if min(now[0][0], now[1][0]) >= cap:
        return
    a, b = (bounds(start[i], now[i], revised[i] or gaps[i]) for i in (0, 1))
    memory_b = start[1][1] < start[0][1]
    cached = {}
    for name, row in out["policies"].items():
        p, q = name if len(name) == 2 else "RR" if name == "legacy" else (name, name)
        key = (a[p], b[q], memory_b and name != "legacy")
        answer = cached.get(key)
        if answer is None:
            answer = order(key[0], key[1], ta, tb, cap, key[2])
            checked, hit = answer
            need(
                bool(hit) == possible
                and (not hit or (ta if hit == 1 else tb) == min(ta, tb))
            )
            cached[key] = answer
        checked, hit = answer
        if checked:
            row[0] += 1 + (checked == 3)
            row[1] += checked == 3
            row[2] += checked != 2
            row[3] += checked != 1
            row[4] += hit == 1
            row[5] += hit == 2


def measure(raw=False):
    # Reuse the original cohort sampler unmodified. Replace just the scoring
    # callback in this single-process replay, never the archived observations.
    def capture(row, *args):
        if "coverage" not in row:
            row["coverage"] = empty()
        review(row["coverage"], *args)

    with patch.object(history, "review", capture):
        if raw:
            data = history.replay()
        else:
            with gzip.open(history.source.CACHE, "rb") as stream:
                data = history.measure(stream)
    panels = {}
    for run, panel in data["panels"].items():
        panels[run] = {}
        for arm, days in panel["cohorts"].items():
            panels[run][arm] = {}
            for day, entry in days.items():
                group = {}
                for name in history.STRATA:
                    result = entry[name].get("coverage", empty())
                    result["policies"] = {
                        k: dict(zip(FIELDS, v, strict=True))
                        for k, v in result["policies"].items()
                    }
                    group[name] = result
                panels[run][arm][day] = group
    return {"source": credit(), "panels": panels}


def validate(data):
    raw = history.OUT.read_bytes()
    need(sha256(raw).hexdigest() == history.PIN)
    prior = json.loads(raw)
    history.validate(prior)
    need(set(data) == {"panels", "source"} and data["source"] == credit())
    need(set(data["panels"]) == set(prior["panels"]))
    for run, arms in data["panels"].items():
        need(set(arms) == set(history.ARMS))
        for arm, days in arms.items():
            need(set(days) == set(map(str, history.DAYS)))
            for day, groups in days.items():
                need(set(groups) == set(history.STRATA))
                for group, row in groups.items():
                    old = prior["panels"][run]["cohorts"][arm][day][group]
                    need(set(row) == set(empty()))
                    for key, pop in (
                        ("pairs", "pairs"),
                        ("possible", "opportunities"),
                        ("equalStart", "equalStart"),
                        ("bothChanged", "feeBoth"),
                    ):
                        need(type(row[key]) is int and row[key] == old["pop"][pop])
                    rules = row["policies"]
                    need(set(rules) == set(MODES))
                    for m in rules.values():
                        history.integers(m, FIELDS)
                        need(m["checks"] == m["checksA"] + m["checksB"])
                        need(m["hitA"] + m["hitB"] == row["possible"])
                        need(
                            row["possible"] <= m["checks"] - m["second"] <= row["pairs"]
                        )
                        for k in "AB":
                            need(
                                max(m["second"], m["hit" + k])
                                <= m["checks" + k]
                                <= row["pairs"]
                            )
                    need(rules["XX"]["checks"] == row["possible"])
                    for new, oldname in (("legacy", "best"), ("NN", "itemBest")):
                        baseline = old[oldname]
                        check = rules[new]
                        need(check["second"] == baseline["seconds"])
                        for k in ("checks", "hitA", "hitB"):
                            need(check[k] == baseline[k])


def totals(data, arm="matched", group="complete"):
    rows = [r[group] for run in data["panels"].values() for r in run[arm].values()]
    return {
        k: {field: sum(r["policies"][k][field] for r in rows) for field in FIELDS}
        for k in MODES
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--replay",
        action="store_true",
        help="Replay local pinned daily stream, falling back to the archive if absent.",
    )
    group.add_argument(
        "--archive",
        action="store_true",
        help="Rebuild the daily stream from both original crawl files in memory.",
    )
    args = parser.parse_args()
    raw = OUT.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    data = json.loads(raw)
    validate(data)
    if args.replay or args.archive:
        need(measure(args.archive or not history.source.CACHE.exists()) == data)
    for label in history.STRATA:
        costs = totals(data, group=label)
        print(
            "Matched",
            label,
            "checks",
            *(f"{name}={costs[name]['checks']}" for name in ("NN", "RR", "EE", "XX")),
        )


if __name__ == "__main__":
    main()
