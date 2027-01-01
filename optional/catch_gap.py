"""Counterfactual coverage of one undisclosed interval after three advance notices."""

import itertools
import json
import sys
from collections import Counter

from tools import offerwatch_catch_gap as gap

from . import catch_window as window

w, need, ROOT = gap.w, gap.need, window.ROOT
PLAN = ROOT / "research/catch-gap-plan.ko.md"
FILE = ROOT / "results/measured/catch-gap.json"
WINDOWS = ((0, 1), (1, 3), (3, 4), (4, 6), (4, 7), (4, 4))
SLOTS = tuple(range(8))
PAIRS = tuple(itertools.combinations(SLOTS, 2))
INTERVALS = tuple(itertools.combinations_with_replacement(SLOTS, 2))
MODES = (
    "prior",
    "fill",
    "regular0",
    "regular1",
    "regular2",
    "regular3",
    "tight",
    "bounded",
    "ties",
    "squares",
)


def sources():
    return [
        window.digest(p)
        for p in (PLAN, __file__, gap.__file__, w.__file__, window.__file__)
    ]


def compare(ms):
    prior = w.points(ms, 2)
    ranking = {v: gap.objective(ms, v) for v in PAIRS}
    old = set(prior)
    full = min((v for v in PAIRS if old.issubset(v)), key=ranking.get)
    squares = min(PAIRS, key=lambda v: (ranking[v][0], ranking[v][2], v))
    plans = {"prior": prior, "fill": full, "squares": squares}
    for i in range(4):
        plans["regular" + str(i)] = (i, i + 4)
    for name, g in (("tight", 2), ("bounded", 3), ("ties", 8)):
        chosen = gap.choose(ms, 2, g)
        need(chosen == min((t for t in PAIRS if ranking[t][1] <= g), key=ranking.get))
        plans[name] = chosen
    return plans


def stock():
    cohorts = {}
    for size in (1, 2):
        for chosen in itertools.combinations(SLOTS, size):
            hits = Counter(dict.fromkeys(range(1, 9), 0))
            for lo, hi in INTERVALS:
                if any(lo <= i <= hi for i in chosen):
                    hits[hi - lo + 1] += 1
            runs = gap.gaps(len(SLOTS), chosen)
            need(
                len(INTERVALS) - sum(hits.values())
                == sum(g * (g + 1) // 2 for g in runs)
            )
            cohorts[chosen] = hits
    return cohorts


def measure():
    table = {k: Counter() for k in MODES}
    lengths = {k: Counter() for k in MODES}
    examples = {}
    hidden = stock()
    count = 0
    for case in itertools.combinations_with_replacement(INTERVALS, 3):
        count += 1
        ms = window.masks(case, SLOTS)
        plans = compare(ms)
        ref = plans["fill"]
        target = window.covered(ms, ref)
        for name, chosen in plans.items():
            advertised = window.covered(ms, chosen)
            found = sum(hidden[chosen].values())
            gap_loss = target - advertised
            need(gap_loss >= 0)
            lengths[name].update(hidden[chosen])
            table[name].update(
                known=advertised,
                visits=len(chosen),
                surprise=found,
                skipped=gap_loss,
                total=advertised * 36 + found,
                reassigned=int(chosen != ref),
                improved=int(found > sum(hidden[ref].values())),
                degraded=int(found < sum(hidden[ref].values())),
            )
            if name == "bounded":
                if gap_loss:
                    examples.setdefault("cost", [case, ref, chosen])
                elif found > sum(hidden[ref].values()):
                    examples.setdefault("gain", [case, ref, chosen])
    return json.loads(
        w.encode(
            {
                "sources": sources(),
                "count": count,
                "table": table,
                "lengths": lengths,
                "examples": examples,
            }
        )
    )


def verify(doc):
    need(doc["sources"] == sources() and doc["count"] == 8436)
    n = doc["count"]
    table = doc["table"]
    need(set(table) == set(doc["lengths"]) == set(MODES))
    for k, s in table.items():
        w.fields(
            s,
            "known",
            "surprise",
            "visits",
            "skipped",
            "total",
            "reassigned",
            "improved",
            "degraded",
        )
        need(all(type(v) is int and v >= 0 for v in s.values()))
        need(s["known"] + s["skipped"] == table["prior"]["known"] <= 3 * n)
        need(s["total"] == s["known"] * 36 + s["surprise"])
        need(s["visits"] == 2 * n if k != "prior" else n <= s["visits"] <= 2 * n)
        bylen = doc["lengths"][k]
        need(set(bylen) == set(map(str, range(1, 9))))
        need(sum(bylen.values()) == s["surprise"] <= n * 36)
        for j in range(1, 9):
            need(type(bylen[str(j)]) is int and 0 <= bylen[str(j)] <= (9 - j) * n)
            if k in ("tight", "bounded") and j > (2 if k == "tight" else 3):
                need(bylen[str(j)] == (9 - j) * n)
    need(
        all(
            table[name]["skipped"] == 0 for name in ("fill", "prior", "ties", "squares")
        )
    )
    need(table["squares"]["surprise"] >= table["ties"]["surprise"])
    return table


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--measure"], ["--replay"]))
    if sys.argv[1:]:
        doc = measure()
        verify(doc)
        if sys.argv[1] == "--measure":
            with FILE.open("x") as f:
                print(w.encode(doc), file=f)
        else:
            need(doc == json.loads(FILE.read_bytes()))
    for name, row in verify(json.loads(FILE.read_bytes())).items():
        print(
            name,
            *[
                row[k]
                for k in (
                    "known",
                    "surprise",
                    "visits",
                    "skipped",
                    "total",
                    "improved",
                    "degraded",
                )
            ],
        )
