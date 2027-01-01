"""Enumerate compact schedules and replay shifted or missing seller windows."""

import hashlib
import itertools
import json
import random
import sys
from collections import Counter
from pathlib import Path

from tools import offerwatch_catch_window as w

ROOT = Path(__file__).resolve().parents[1]
need = w.need
PLAN = ROOT / "research/catch-window-plan.ko.md"
FILE = ROOT / "results/measured/catch-window.json"
GROUPS = ((0, 2), (2, 3), (2, 3), (3, 5), (3, 5), (5, 7))
MODES = ("regular", "biggest", "earliest", "exact")
SCENES = ("current", "late", "shift", "cancel", "partial", "even")
LIMITS = (1, 2, 4, 8)


def digest(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def sources():
    return [digest(p) for p in (PLAN, __file__, w.__file__)]


def rows(bounds, base, period):
    return sorted(
        [
            {
                "sku": f"WX-{i + 1}",
                "start_ms": base + a * period - 2000,
                "end_ms": base + z * period + 6000,
            }
            for i, (a, z) in enumerate(bounds)
        ],
        key=lambda x: x["sku"],
    )


def policy(offers, slots, k):
    return {
        "consent": True,
        "until_ms": slots[-1] + 8000,
        "skus": [s["sku"] for s in offers],
        "slots_ms": slots,
        "visits": k,
        "settle_ms": 1000,
        "reserve_ms": 5000,
        "grace_ms": 500,
    }


def masks(bounds, slots):
    return [
        sum(1 << n for n, (a, z) in enumerate(bounds) if a <= t <= z) for t in slots
    ]


def regular(n, k, phase=None):
    gap = n // k
    need(n % k == 0)
    offset = gap // 2 if phase is None else phase
    return tuple(range(offset, n, gap))


def choose(mode, ms, k):
    if mode == "exact":
        return w.points(ms, k)
    if mode == "regular":
        return regular(len(ms), k)
    out = []
    removed = 0
    for _ in range(k):
        rest = [v & ~removed for v in ms]
        if not any(rest):
            break
        if mode == "biggest":
            j = max(range(len(ms)), key=lambda j: rest[j].bit_count())
        else:
            need(mode == "earliest")
            j = next(
                i
                for i, m in enumerate(rest)
                if m and (i + 1 == len(rest) or m & ~rest[i + 1])
            )
        out.append(j)
        removed |= rest[j]
    return tuple(sorted(out))


def covered(ms, indices):
    seen = 0
    for i in indices:
        seen |= ms[i]
    return seen.bit_count()


def exhaustive():
    ranges = list(itertools.combinations_with_replacement(range(8), 2))
    choices = [v for k in range(3) for v in itertools.combinations(range(8), k)]
    stats = {mode: Counter() for mode in (*MODES, "best_phase")}
    count = 0
    examples = {}
    for case in itertools.combinations_with_replacement(ranges, 4):
        ms = masks(case, range(8))

        def rank(x, ms=ms):
            return (-covered(ms, x), len(x), x)

        goal = min(choices, key=rank)
        best = covered(ms, goal)
        for mode, metric in stats.items():
            if mode == "best_phase":
                selected = min((regular(8, 2, s) for s in range(4)), key=rank)
            else:
                selected = choose(mode, ms, 2)
            if mode == "exact":
                need(selected == goal)
            got = covered(ms, selected)
            metric.update(hit=got, ties=int(got == best), lost=best - got)
            if got != best and mode not in examples:
                examples[mode] = [case, selected, goal]
        count += 1
    return {"count": count, "totals": stats, "examples": examples}


def replay():
    rand = random.Random(24001)
    tables = {}
    for shape in ("uniform", "cluster"):
        table = {
            s: {
                str(k): {m: Counter() for m in (*MODES, "best_phase", "oracle")}
                for k in LIMITS
            }
            for s in SCENES
        }
        for _ in range(240):
            centers = rand.sample(range(24), 3)
            offers = []
            for _sku in range(24):
                t = (
                    rand.randrange(24)
                    if shape == "uniform"
                    else max(0, min(23, rand.choice(centers) + rand.randint(-1, 1)))
                )
                offers.append((t, min(23, t + rand.randrange(5))))
            offsets = [rand.randint(-2, 2) for _ in offers]
            changed = [
                (a + d, z + d) for (a, z), d in zip(offers, offsets, strict=True)
            ]
            empty = (-10, -10)
            active = [v if rand.randrange(5) else empty for v in offers]
            published = [v if rand.randrange(2) else empty for v in offers]
            for scene in SCENES:
                slots = list(range(0, 24, 2 if scene == "even" else 1))
                actual = {
                    "late": [(a + 1, z + 1) for a, z in offers],
                    "shift": changed,
                    "cancel": active,
                }.get(scene, offers)
                declared = published if scene == "partial" else offers
                ms = masks(declared, slots)
                full = masks(actual, slots)
                for k in LIMITS:
                    for mode, stats in table[scene][str(k)].items():
                        if mode == "oracle":
                            selected = choose("exact", full, k)
                        elif mode == "best_phase":
                            # Use the budget across the actual allowed slots, including odd gaps.
                            selected = max(
                                phases(len(slots), k), key=lambda x: covered(full, x)
                            )
                        elif mode == "regular":
                            selected = phases(len(slots), k)[len(slots) // 2]
                        else:
                            selected = choose(mode, ms, k)
                        found = covered(full, selected)
                        stats.update(
                            reachable=covered(full, range(len(slots))),
                            items=len(offers),
                            hit=found,
                            visits=len(selected),
                            carts=found,
                        )
        tables[shape] = table
    return tables


def phases(n, k):
    # Rotate an evenly spaced schedule by fractions of its period.
    return [tuple((n * i + s) // k for i in range(k)) for s in range(n)]


def measure():
    return json.loads(
        w.encode({"sources": sources(), "mini": exhaustive(), "sim": replay()})
    )


def verify(doc):
    need(doc["sources"] == sources())
    mini = doc["mini"]
    need(mini["count"] == 82251)
    need(mini["totals"]["exact"]["ties"] == mini["count"])
    for row in mini["totals"].values():
        need(row["hit"] + row["lost"] == mini["totals"]["exact"]["hit"])
    need(set(doc["sim"]) == {"uniform", "cluster"})
    for table in doc["sim"].values():
        need(set(table) == set(SCENES))
        for scene, tiers in table.items():
            need(set(tiers) == set(map(str, LIMITS)))
            for k, modes in tiers.items():
                need(set(modes) == {*MODES, "best_phase", "oracle"})
                need(modes["best_phase"]["hit"] >= modes["regular"]["hit"])
                if scene in ("current", "even"):
                    need(modes["exact"] == modes["oracle"])
                for stat in modes.values():
                    w.fields(stat, "items", "reachable", "visits", "carts", "hit")
                    need(all(type(v) is int and v >= 0 for v in stat.values()))
                    need(
                        stat["visits"] <= 240 * int(k)
                        and stat["carts"]
                        == stat["hit"]
                        <= modes["oracle"]["hit"]
                        <= stat["reachable"]
                        <= stat["items"]
                        == 5760
                    )
    return doc


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--measure"], ["--replay"]))
    if sys.argv[1:]:
        data = verify(measure())
        if sys.argv[1] == "--measure":
            with FILE.open("x") as f:
                print(w.encode(data), file=f)
        else:
            need(data == json.loads(FILE.read_bytes()))
    data = verify(json.loads(FILE.read_bytes()))
    print(data["mini"])
    for shape, table in data["sim"].items():
        for s in SCENES:
            print(shape, s, [(m, v["hit"]) for m, v in table[s]["2"].items()])
