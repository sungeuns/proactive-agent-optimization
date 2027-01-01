"""Validate retained change records against public badge decision functions."""

import inspect
from collections import Counter
from functools import lru_cache

from tools import offerwatch_renew_firstbadge as badge

from . import catch_renew_dailywatch_prices as hk

PLAN = hk.ROOT / "research/catch-renew-firstbadge-keep-strict.ko.md"
OUT = hk.ROOT / "results/catch-renew-firstbadge-keep-strict.json"
PLAN_PIN = "8cc6cc6b75b930cb8e38519791241e9c2f11a8df3d78b621e7502d50f7a157b1"
PIN = "89afaf858827993671ef54246abac2174fc582e295a029ce2d963b79b790cbc8"
TAGS = (
    "known",
    "held",
    "low",
    "direct",
    "repeat",
    "witness_direct",
    "witness_repeat",
    "unresolved",
    "active",
)

need = hk.need


def source_digest():
    return hk.digest(
        "".join(
            inspect.getsource(f)
            for f in (
                badge.need,
                badge.positive,
                badge.record,
                badge.check,
                badge.status,
                badge.witnessed,
            )
        ).encode()
    )


def history(prices):
    """Revision numbers advance only when the amount changes, not on repeated days."""
    begin, seq, tail = 0, 0, ()
    rows = []
    for day, p in enumerate(prices):
        if p is None:
            begin, seq, tail = day + 1, 0, ()
            rows.append(None)
            continue
        if not tail or tail[-1] != p:
            tail = (*tail[-9:], p)
            seq += 1
        rows.append((begin, seq, tail))
    return rows


@lru_cache(maxsize=120000)
def decisions(seq, tail, last, cap):
    # Abstract integer comparisons. The sample shop label is not a currency conversion.
    row = badge.record("test", "X", last + 1 - len(tail), list(tail))
    return badge.status(row, seq, cap), badge.witnessed(row, seq, cap)


def classify(prices, cap, points, intervals, depths, book):
    for name, pairs in intervals.items():
        table = book[name]
        for start, end in pairs:
            if points[end] is None or points[end][0] > start:
                continue
            _, n, tail = points[end]
            seq = points[start][1]
            if prices[end] > cap:
                for d in depths:
                    table[d]["known"] += 1
                    table[d]["held"] += n - seq >= d
                continue
            early = prices[start] > cap
            entry = early or max(prices[start : end + 1]) > cap
            for d in depths:
                record = table[d]
                record["known"] += 1
                record["low"] += 1
                view = tail[-d:]
                old = n - seq >= d
                record["held"] += old
                strict, witness = decisions(seq, view, n, cap)
                need(strict == ("unknown" if old else "check" if entry else "quiet"))
                expected = entry if not old else max(view) > cap
                need(
                    witness == ("check" if expected else "unknown" if old else "quiet")
                )
                need(not expected or entry)
                record["unresolved"] += witness == "unknown"
                if entry:
                    record["active"] += 1
                    tag = "direct" if early else "repeat"
                    record[tag] += strict == "check"
                    record["witness_" + tag] += witness == "check"


def table(panels, base):
    doc = {}
    for pct in base.PCTS:
        doc[str(pct)] = {
            name: {d: Counter(dict.fromkeys(TAGS, 0)) for d in base.DEPTHS}
            for name in base.SCHEDULES
        }
    for median, prices in panels:
        points = history(prices)
        for pct in base.PCTS:
            classify(
                prices,
                median * pct // 100,
                points,
                base.SCHEDULES,
                base.DEPTHS,
                doc[str(pct)],
            )
    return doc


def build(panels, base):
    need(hk.digest(PLAN.read_bytes()) == PLAN_PIN)
    years = {str(m["year"]): table(values, base) for m, values in panels}
    total = table([], base)
    for group in years.values():
        for pct, schedule in group.items():
            for name, depths in schedule.items():
                for d, record in depths.items():
                    total[pct][name][d].update(record)
    return {
        "plan": PLAN_PIN,
        "functions": source_digest(),
        "baseline": base.PIN,
        "years": years,
        "total": total,
    }


def validate(doc, orig, base):
    need(doc["plan"] == PLAN_PIN == hk.digest(PLAN.read_bytes()))
    need(doc["functions"] == source_digest() and doc["baseline"] == base.PIN)
    need(set(doc["years"]) == set(orig["years"]))
    for board, prev in [(doc["total"], orig["total"])] + [
        (v, orig["years"][year]["scores"]) for year, v in doc["years"].items()
    ]:
        need(set(board) == set(prev))
        for pct, schedule in board.items():
            need(set(schedule) == set(base.SCHEDULES))
            for name, depths in schedule.items():
                row = prev[pct][name]
                need(set(depths) == set(map(str, base.DEPTHS)))
                for d, rec in depths.items():
                    need(set(rec) == set(TAGS))
                    need(all(type(v) is int and v >= 0 for v in rec.values()))
                    need(
                        rec["known"] == row["known"]
                        and rec["low"] == row["stable"] + row["eligible"]
                        and rec["active"] == row["eligible"]
                    )
                    need(rec["unresolved"] <= rec["held"] <= rec["known"])
                    need(rec["witness_repeat"] == row["keep"]["changes"]["hits"][d])
                    for k in ("repeat", "direct"):
                        need(rec[k] <= rec["witness_" + k] <= row[k])
                    withheld = rec["active"] - rec["repeat"] - rec["direct"]
                    rescued = (
                        rec["witness_direct"]
                        + rec["witness_repeat"]
                        - rec["repeat"]
                        - rec["direct"]
                    )
                    need(
                        withheld <= rec["held"]
                        and rescued + rec["unresolved"] <= rec["held"]
                    )
                    if board is doc["total"]:
                        for col, n in rec.items():
                            need(
                                n
                                == sum(
                                    y[pct][name][d][col] for y in doc["years"].values()
                                )
                            )
    return doc


def frozen(orig, base):
    import json

    raw = OUT.read_bytes()
    need(hk.digest(raw) == PIN)
    return validate(json.loads(raw), orig, base)
