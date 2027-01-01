"""After-the-fact study of earliest-slot preference when announcement coverage ties."""

import itertools
import json
import sys
from collections import Counter

from tools import offerwatch_catch_gap_priority as pref

from . import catch_gap as base

w, need, gap = base.w, base.need, base.gap
FILE = base.ROOT / "results/measured/catch-gap-priority.json"
PLAN = base.ROOT / "research/catch-gap-priority-plan.ko.md"
NAMES = ("keep", "spread", "opening", "cap3", "first3")


def sources():
    return [
        base.sources(),
        *[base.window.digest(p) for p in (PLAN, __file__, pref.__file__)],
    ]


def decisions(ms):
    first = pref.opening_masks(ms)

    def rank(pair):
        cost, longest, sq, path = gap.objective(ms, pair)
        return cost, -sum(first[i].bit_count() for i in pair), longest, sq, path

    old = w.points(ms, 2)
    keep = min(
        (pair for pair in base.PAIRS if set(old) <= set(pair)),
        key=lambda v: gap.objective(ms, v),
    )
    result = {"keep": keep}
    for n, cap, early in (
        ("spread", 8, False),
        ("opening", 8, True),
        ("cap3", 3, False),
        ("first3", 3, True),
    ):
        result[n] = (pref.by_first if early else gap.choose)(ms, 2, cap)
        if early:
            need(
                result[n]
                == min((p for p in base.PAIRS if max(gap.gaps(8, p)) <= cap), key=rank)
            )
    return result


def measure():
    table = {k: Counter() for k in NAMES}
    hidden = base.stock()
    for case in itertools.combinations_with_replacement(base.INTERVALS, 3):
        ms = base.window.masks(case, base.SLOTS)
        first = pref.opening_masks(ms)
        for k, pair in decisions(ms).items():
            table[k].update(
                cases=1,
                visits=len(pair),
                known=base.window.covered(ms, pair),
                initial=sum(first[i].bit_count() for i in pair),
                unknown=sum(hidden[pair].values()),
                unknown_initial=sum(8 - i for i in pair),
            )
    return json.loads(w.encode({"sources": sources(), "table": table}))


def verify(doc):
    need(doc["sources"] == sources())
    table = doc["table"]
    need(set(table) == set(NAMES))
    controls = base.verify(json.loads(base.FILE.read_bytes()))
    for name, record in table.items():
        w.fields(
            record, "cases", "visits", "known", "initial", "unknown", "unknown_initial"
        )
        need(all(type(v) is int and v >= 0 for v in record.values()))
        need(record["cases"] == 8436 and record["visits"] == 16872)
        need(
            record["initial"] <= record["known"] <= 25308
            and record["unknown_initial"] <= record["unknown"] <= 303696
        )
        ref = controls[
            {
                "keep": "fill",
                "spread": "ties",
                "opening": "ties",
                "cap3": "bounded",
                "first3": "bounded",
            }[name]
        ]
        need(record["known"] == ref["known"])
        if name not in ("opening", "first3"):
            need(record["unknown"] == ref["surprise"])
    need(
        table["opening"]["initial"]
        >= max(table[k]["initial"] for k in ("spread", "keep"))
    )
    need(table["first3"]["initial"] >= table["cap3"]["initial"])
    return table


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--measure"], ["--replay"]))
    if sys.argv[1:]:
        data = measure()
        verify(data)
        if sys.argv[1] == "--measure":
            with FILE.open("x") as f:
                print(w.encode(data), file=f)
        else:
            need(data == json.loads(FILE.read_bytes()))
    print(verify(json.loads(FILE.read_bytes())))
