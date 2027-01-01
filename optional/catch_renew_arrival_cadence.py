"""Expected first-day evidence when periodic and advance bookings overlap."""

import json
import sys
from collections import defaultdict
from functools import lru_cache
from hashlib import sha256
from math import comb, fsum

from . import catch_renew_arrival_notice as notice

need = notice.need
PERIODS = (0, 28, 21, 14, 7, 5, 4, 3, 2, 1)
P, Q = 950, 10
PLAN = notice.PLAN.with_name("catch-renew-arrival-cadence-plan.ko.md")
OUT = notice.OUT.with_name("catch-renew-arrival-cadence.json")
PIN = "7d20874bded23653174884c507fb2b0cf6d7acb1716abf46371ad2e2a9774108"


@lru_cache(maxsize=4096, typed=True)
def bookings(days, lead, p, q):
    """Probability mass over the seven quoted days, oldest first in the low bit."""
    need(type(lead) is int and 1 <= lead <= 7 and len(days) == lead + 6)
    need(
        set(days) <= set("yn-")
        and all(type(x) is int and 0 <= x <= 1000 for x in (p, q))
    )
    masses = {0: 1}
    for j, label in enumerate(days):
        weight = {"y": p, "n": q, "-": 0}[label]
        cover = sum(1 << i for i in range(max(0, j - lead + 1), min(j + 1, 7)))
        acc = defaultdict(int)
        for seen, mass in masses.items():
            if weight:
                acc[seen | cover] += mass * weight
            if weight < 1000:
                acc[seen] += mass * (1000 - weight)
        masses = acc
    need(sum(masses.values()) == 1000 ** len(days))
    return tuple(masses.items())


@lru_cache(maxsize=65536, typed=True)
def supplement(seen, eligible, period, random):
    yesterday = 1 << 6

    def complete(bits):
        return int(bool(bits & yesterday) and (eligible & bits).bit_count() >= 5)

    if not period or complete(seen):
        return complete(seen)
    if not random:
        # All possible offsets of a fixed schedule. Empty offsets still cost zero here.
        return (
            sum(
                complete(seen | sum(1 << i for i in range(j, 7, period)))
                for j in range(min(period, 7))
            )
            / period
        )
    # Yesterday is required even if its price falls below the qualifying threshold.
    chance = 1 if seen & yesterday else 1 / period
    fixed = seen | yesterday
    lack = 5 - (eligible & fixed).bit_count()
    free = (eligible & ~fixed).bit_count()
    return (
        chance
        * sum(
            comb(free, i) * (period - 1) ** (free - i)
            for i in range(max(0, lack), free + 1)
        )
        / period**free
    )


def probability(days, flags, lead, p, q, period, random):
    need(len(flags) == 7 and set(flags) <= set("01x"))
    need(type(period) is int and period >= 0 and type(random) is bool)
    dist = bookings(days, lead, p, q)
    if flags[-1] == "x" or flags.count("1") < 5:
        return 0.0
    eligible = sum(1 << i for i, flag in enumerate(flags) if flag == "1")
    return fsum(
        weight * supplement(mask, eligible, period, random) for mask, weight in dist
    ) / 1000 ** len(days)


def payload():
    raw = notice.OUT.read_bytes()
    need(sha256(raw).hexdigest() == notice.PIN)
    data = json.loads(raw)
    base = notice.cohort.read()["panels"]
    summary = {}
    for panel, families in data["histograms"].items():
        n = base[panel]["cost"]["allYesterday"]["attempted"]
        ref = base[panel]["requests"]["initial"]
        full = ref["arms"]["allYesterday"]["confirmed"]
        rows = []
        for lead in notice.LEAD:
            h = families["large"][str(lead)]
            cost = fsum(
                count
                * (1 - (1 - P / 1000) ** int(code[0]) * (1 - Q / 1000) ** int(code[1]))
                for code, count in sorted(h["cost"].items())
            )
            expected, confirmed = notice.summarize(h, P, Q, lead)
            need(round(cost, 5) == expected and sum(h["cost"].values()) == n)
            for period in PERIODS:
                checks = cost + (n - cost) / period if period else cost
                scores = []
                for random in (False, True):
                    result = fsum(
                        count
                        * probability(*pair.split("/"), lead, P, Q, period, random)
                        for pair, count in sorted(h["hits"].items())
                    )
                    hits = round(result, 5)
                    need(confirmed <= hits <= full)
                    if period == 0:
                        need(hits == confirmed)
                    if period == 1:
                        need(hits == full and round(checks, 5) == n)
                    scores.append(hits)
                rows.append([lead, period, round(checks, 5), *scores])
        summary[panel] = rows
    return {
        "source": notice.PIN,
        "plan": sha256(PLAN.read_bytes()).hexdigest(),
        "family": "large",
        "targetPer1000": P,
        "extraPer1000": Q,
        "columns": [
            "leadDays",
            "intervalOrZero",
            "expectedChecks",
            "periodic",
            "independent",
        ],
        "summary": summary,
    }


def main():
    result = payload()
    if sys.argv[1:] == ["--write"]:
        OUT.write_text(json.dumps(result, indent=2) + "\n")
        print(sha256(OUT.read_bytes()).hexdigest())
    raw = OUT.read_bytes()
    if sys.argv[1:] != ["--write"]:
        need(sha256(raw).hexdigest() == PIN)
    need(json.loads(raw) == result)
    print("cadence", len(PERIODS) * len(notice.LEAD) * 2, "comparisons per cohort")


if __name__ == "__main__":
    main()
