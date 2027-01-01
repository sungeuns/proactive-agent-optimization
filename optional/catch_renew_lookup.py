"""Replay equal-budget searches from anonymized per-rank stopping costs."""

import hashlib
import json
import sys
from collections import Counter

from . import catch_renew_holdout as h

PLAN = h.PLAN.with_name("catch-renew-lookup-plan.ko.md")
FILE = h.FILE.with_name("catch-renew-lookup.json")
PLAN_PIN = "356c9a4eda0251361a04a4a3ac0be8271156aa1d37c4417e7a4f7cbd833ce230"
check = h.check
BUDGETS = (4, 8, 16, 32, 64, 128, None)
SLOTS = 4


def digest(a):
    return hashlib.sha256(h.encode(a)).hexdigest()


def rank_record(path, a, b):
    final = path[b]
    raw = changes = 0
    prev = None
    qualifies = False
    for j in range(b - 1, a, -1):
        v = path[j]
        raw += 1
        changes += v != prev
        prev = v
        if v <= 0:
            qualifies = -v > final
            break
    # Independent forward pass, preserving invalidations.
    latest = None
    known = True
    for v in path[a + 1 : b]:
        if v == 0:
            latest = None
            known = False
        elif v < 0:
            latest = -v
    check(qualifies == (latest is not None and latest > final))
    return [raw, changes, int(qualifies), int(known)]


def collect():
    check(h.cal.digest(PLAN) == PLAN_PIN)
    out = {}
    for key, lab in h.PANEL.items():
        paths, pairs, audit = h.load_panel(lab)
        sets = []
        for index in range(8):
            market = {k: p for k, p in paths.items() if k % 8 == index}
            for a, b, _ in pairs:
                ordered = sorted(
                    (p[b], k) for k, p in market.items() if p[a] > 0 and p[b] > 0
                )
                data = [rank_record(market[k], a, b) for _, k in ordered]
                sets.append([b - a - 1, data])
        out[key] = {"audit": audit, "sets": sets}
    return out


PIN = "7650a56b0b5196c3d6756383b5d559f27e3875ea9b0e2bca22840c2c355d9cc5"
MODES = ("price", "scan", "round", "changes", "index", "seller")


def select(rows, mode, cap):
    from tools.offerwatch_renew_lookup import walk

    check(mode in MODES)
    if mode == "price":
        return list(range(min(len(rows), SLOTS))), 0
    if mode == "seller":
        return [i for i, r in enumerate(rows) if r[2]][:SLOTS], 0

    def read(key, offset):
        entry = rows[key]
        stop = 1 if mode == "index" else entry[int(mode == "changes")]
        if offset + 1 < stop:
            return "more"
        check(offset + 1 == stop)
        return "take" if entry[2] else "stop"

    result = walk(
        range(len(rows)),
        read,
        slots=SLOTS,
        reads=sum(x[0] for x in rows) if cap is None else cap,
        rotate=mode == "round",
    )
    return result["check"], result["reads"]


def metrics(rows, picked, count, oracle):
    hits = sum(int(rows[i][2] and rows[i][3]) for i in picked)
    unknown = sum(int(not rows[i][3]) for i in picked)
    return Counter(
        lists=1,
        hits=hits,
        unknown=unknown,
        outside=len(picked) - hits - unknown,
        reads=count,
        empty=SLOTS - len(picked),
        kept=len(set(picked) & set(oracle)),
        equal=int(picked == oracle),
        same_size_different=int(len(picked) == len(oracle) and picked != oracle),
    )


def report(group):
    check(len(group["sets"]) == 120)
    sums = {}
    for depth, rows in group["sets"]:
        check(type(depth) is int and depth > 0)
        for row in rows:
            n, c, v, k = row
            check(
                all(type(x) is int for x in row)
                and 1 <= c <= n <= depth
                and k in (0, 1)
                and v in (0, 1)
            )
        reference, _ = select(rows, "seller", None)
        for limit in BUDGETS:
            for mode in MODES:
                chosen, n = select(rows, mode, limit)
                check(limit is None or n <= limit)
                if mode not in ("round", "price"):
                    check(chosen == reference[: len(chosen)])
                    if limit is None:
                        check(chosen == reference)
                score = metrics(rows, chosen, n, reference)
                sums.setdefault(str(limit or "open"), {}).setdefault(
                    mode, Counter()
                ).update(score)
    return sums


def calculate(data):
    check(h.cal.digest(PLAN) == PLAN_PIN and digest(data) == PIN)
    return {
        "plan": PLAN_PIN,
        "data": data,
        "scores": {k: report(group) for k, group in data.items()},
    }


def verify(doc):
    check(h.encode(doc) == h.encode(calculate(doc["data"])))
    return doc["scores"]


if __name__ == "__main__":
    check(sys.argv[1:] in ([], ["--replay"]))
    data = json.loads(FILE.read_bytes())
    scores = verify(data)
    if sys.argv[1:]:
        check(h.encode(data["data"]) == h.encode(collect()))
    for name, results in scores.items():
        print(name, json.dumps(results["16"], sort_keys=True))
