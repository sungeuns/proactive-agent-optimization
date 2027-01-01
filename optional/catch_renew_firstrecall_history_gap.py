"""Compare independent cart fallback calls with equal-capacity ordering controls."""

from collections import Counter
from functools import lru_cache
from math import fsum
from pathlib import Path

from . import catch_renew_firstrecall_history_replay as replay

src, need, N = replay.src, replay.need, replay.N
PLAN = src.ROOT / "research/catch-renew-firstrecall-history-gap-plan.ko.md"
RULES = ("none", "all", "visible", "sweep", "latest")
SHARES = ("random", "recent", "distance", "oracle")
GAPS = {f"{i}-{i + 1}": (i, i + 1) for i in range(1, N)}
GAPS["lag"] = tuple(range(1, N + 1))


def attempt(name, active, wait, last):
    """No access to the current answer or any later value."""
    need(name in RULES)
    return (
        name == "all"
        or name == "visible"
        and active
        or name == "sweep"
        and (active or wait % 2 == 0)
        or name == "latest"
        and last
    )


@lru_cache(maxsize=5000)
def direct(bits, case):
    answers = {}
    for rule in RULES:
        active = True
        last = True
        missing = 0
        private = resume = lost = 0
        for i, bit in enumerate(bits, 1):
            if i in GAPS[case]:
                if case == "lag":
                    last = bits[i - 2] if i > 1 else True
                missing += 1
                checked = attempt(rule, active, missing, last)
                active = checked and bit
                private += checked
                lost += bit and not active
            else:
                resume += not active and bit
                active = last = bit
                missing = 0
            need(not active or bit)
        answers[rule] = (private, resume, lost)
    return answers


def groups(paths):
    out = Counter()
    for p, n in paths.items():
        out[tuple(c == "V" for c in p)] += n
    return out


def quota(buckets, slots):
    """Expected valid hits when ties are randomly sampled, without replacement."""
    hits = 0
    for k in sorted(buckets):
        count, good = buckets[k]
        need(0 <= good <= count and count > 0)
        taken = min(count, slots)
        hits += taken * good / count
        slots -= taken
        if not slots:
            break
    need(slots == 0)
    return hits


def fixed(paths, step, fresh):
    # The ranked value uses only the signal prefix received before the present.
    simple = {}
    distance = {}
    n = valid = 0
    for bits, amount in paths.items():
        known = (True,) + bits[:fresh]
        age = known[::-1].index(True)
        take = amount * bits[step - 1]
        for boxes, k in ((simple, int(age > 0)), (distance, age)):
            current = boxes.setdefault(k, [0, 0])
            current[0] += amount
            current[1] += take
        n += amount
        valid += take
    cap = n // 2
    hits = {
        "random": valid * cap / n if n else 0,
        "recent": quota(simple, cap),
        "distance": quota(distance, cap),
        "oracle": min(valid, cap),
    }
    need(all(0 <= v <= hits["oracle"] + 1e-9 for v in hits.values()))
    return n, valid, cap, hits


def compare(cells, case):
    rows = {k: [0, 0, 0] for k in RULES}
    hits = {k: [] for k in SHARES}
    attempts = valid = slots = 0
    for paths in cells:
        for step in GAPS[case]:
            fresh = step - 1 if case == "lag" else GAPS[case][0] - 1
            n, v, cap, good = fixed(paths, step, fresh)
            attempts += n
            slots += cap
            valid += v
            for name, x in good.items():
                hits[name].append(x)
        for bits, tally in paths.items():
            for k, s in direct(bits, case).items():
                for i, x in enumerate(s):
                    rows[k][i] += x * tally
    need(rows["all"][0] == attempts and rows["all"][2] == rows["none"][0] == 0)
    need(rows["none"][2] == valid)
    return {
        "requests": attempts,
        "valid": valid,
        "fallback": {
            k: dict(zip(("during", "outside", "lost"), r, strict=True))
            for k, r in rows.items()
        },
        "slots": slots,
        "expectedLost": {k: round(valid - fsum(v), 3) for k, v in hits.items()},
    }


def study(raw):
    cells = []
    for market in raw["markets"].values():
        for store in market["stores"].values():
            for day in store[:-N]:
                for row in day.values():
                    cells.append(groups(row["patterns"]))
    return {
        "plan": src.sim.SHA(PLAN),
        "code": src.sim.SHA(Path(__file__)),
        "conditions": {case: compare(cells, case) for case in GAPS},
        "scope": "The private check is instantaneous during a public notification outage. No stale offers shown when the check fails or is skipped. Fractional losses are expectations under uniform ties.",
    }
