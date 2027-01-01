"""Fixed groups formed strictly before looking at endpoint coverage or outcomes."""

import argparse
import hashlib
import json
from collections import Counter

from . import catch_renew_minimum as m

OUT = m.OUT.with_name("catch-renew-baskets.json")
PLAN = m.PLAN.with_name("catch-renew-baskets-plan.ko.md")
PIN = "aba24ed6b9057691182cace794fbd0362ef128361f07fb288f78528a0eee54f0"
RESULT = "d979ddece04fe627f6ff08f70dbe12b190648bdea746af6cb8f32eda139fa2a3"
ARMS = ("plain", "drop", "change", "extra", "fallback", "proof")
check = m.check


def groups(start, series):
    keys = [k for k, row in series.items() if row[0] > 0]
    ordered = sorted(keys, key=lambda k: hashlib.sha256(m.encode([start, k])).digest())
    return [ordered[i : i + 16] for i in range(0, len(ordered) - 15, 16)], len(
        ordered
    ) % 16


def vector(path):
    first, last = path[0], path[-1]
    check(first > 0)
    middle = path[(len(path) - 1) // 2]
    regular = next((-v for v in reversed(path[1:-1]) if v < 0), 0)
    return first, last, 0 < last < regular, 0 < last < -middle, 0 in path[1:-1]


def decisions(table):
    check(len(table) == 16)
    current = sorted((row[1], i) for i, row in enumerate(table) if row[1] > 0)

    def take(condition):
        return next((i for p, i in current if condition(i)), None)

    best = take(lambda _: True)
    drop = take(lambda i: table[i][0] > table[i][1])
    change = take(lambda i: table[i][0] != table[i][1])
    extra = take(lambda i: table[i][3])
    goal = take(lambda i: table[i][2])
    return [
        best,
        *[best if k is None else k for k in (drop, change)],
        extra,
        best if extra is None else extra,
        goal,
    ]


def grade(table, summary):
    picks = decisions(table)
    goal = picks[-1]
    d = summary
    d["groups"] += 1
    d["eligible"] += int(goal is not None)
    d["single"] += int(sum(row[2] for row in table) == 1)
    d["end_missing"] += sum(row[1] == 0 for row in table)
    d["gap_missing"] += sum(row[4] for row in table)
    d["complete"] += int(all(r[1] != 0 and not r[4] for r in table))
    d["complete_eligible"] += int(
        goal is not None and all(r[1] != 0 and not r[4] for r in table)
    )
    d["complete_plain"] += int(
        all(r[1] != 0 and not r[4] for r in table)
        and picks[0] is not None
        and table[picks[0]][2]
    )
    for arm, pick in zip(ARMS, picks, strict=True):
        hit = pick is not None and table[pick][2]
        d[arm + "_hit"] += int(hit)
        d[arm + "_best"] += int(hit and table[pick][1] == table[goal][1])
        d[arm + "_other"] += int(pick is not None and not hit)
        d[arm + "_hold"] += int(pick is None)
        d[arm + "_held_good"] += int(pick is None and goal is not None)


def score(panels, gap):
    byday = []
    for t, series in enumerate(panels[:-gap]):
        baskets, remainder = groups(t, series)
        d = Counter(tail=remainder)
        for basket in baskets:
            grade(
                [
                    vector([p.get(k, (0, None))[0] for p in panels[t : t + gap + 1]])
                    for k in basket
                ],
                d,
            )
        byday.append(dict(d))
    grand = Counter()
    for d in byday:
        grand.update(d)
    return {"days": byday, "total": dict(grand)}


def sources():
    check(m.sha(PLAN.read_bytes()) == PIN and m.sha(m.OUT.read_bytes()) == m.RESULT)
    return {
        "plan": PIN,
        "minimum": m.RESULT,
        "module": m.sha(
            m.e.ROOT.joinpath("optional/catch_renew_minimum.py").read_bytes()
        ),
    }


def replay():
    result = {"inputs": sources(), "stores": {}}
    raw = m.inputs()
    for name in ("coles22", "wool22"):
        base, records, store = raw[name]
        panels = [m.panel(base, r, store, name == "coles22")[0] for r in records]
        result["stores"][name] = {str(gap): score(panels, gap) for gap in m.GAPS}
    return result


def audit(doc):
    check(doc["inputs"] == sources() and set(doc["stores"]) == {"coles22", "wool22"})
    for store in doc["stores"].values():
        check(set(store) == set(map(str, m.GAPS)))
        for gap, stats in store.items():
            check(len(stats["days"]) == 22 - int(gap))
            total = Counter()
            for day in stats["days"]:
                d = Counter(day)
                total.update(d)
                check(all(type(n) is int and n >= 0 for n in day.values()))
                check(
                    d["tail"] < 16
                    and d["eligible"] <= d["groups"]
                    and d["single"] <= d["eligible"]
                )
                check(
                    d["complete_plain"]
                    <= d["complete_eligible"]
                    <= d["complete"]
                    <= d["groups"]
                )
                check(
                    d["proof_hit"] == d["proof_best"] == d["eligible"]
                    and d["proof_other"] == d["proof_held_good"] == 0
                )
                check(d["extra_hit"] <= d["fallback_hit"])
                for a in ARMS:
                    check(
                        d[a + "_hit"] + d[a + "_other"] + d[a + "_hold"] == d["groups"]
                    )
                    check(d[a + "_best"] <= d[a + "_hit"] <= d["eligible"])
                    check(
                        d[a + "_held_good"] <= d[a + "_hold"]
                        and d[a + "_held_good"] + d[a + "_hit"] <= d["eligible"]
                    )
            check(dict(total) == stats["total"])
    return doc


def read():
    raw = OUT.read_bytes()
    check(m.sha(raw) == RESULT)
    return audit(json.loads(raw))


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--replay", action="store_true")
    args = cli.parse_args()
    if args.replay:
        check(m.encode(audit(replay())) == OUT.read_bytes())
    for name, store in read()["stores"].items():
        for gap, stats in store.items():
            d = stats["total"]
            print(
                name,
                gap,
                [
                    d[k]
                    for k in (
                        "groups",
                        "eligible",
                        "single",
                        "complete",
                        "complete_eligible",
                        "complete_plain",
                    )
                ],
                [[d[a + "_" + k] for k in ("hit", "other", "best")] for a in ARMS],
            )
