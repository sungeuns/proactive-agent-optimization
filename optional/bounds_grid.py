"""Sensitivity to personal ceilings and flat fees on the same price tapes."""

import argparse
import hashlib
import itertools
import json
from collections import defaultdict
from functools import lru_cache
from statistics import median

from tools.sale_times import require

from . import bounds_history as base

OUT = base.OUT.with_name("bounds-grid.json")
PLAN = base.PLAN.with_name("bounds-grid-plan.ko.md")
PIN = "4f0172e1146111bb1db361d3711adcd574255963b2be7b5289b2be2656f90cff"
SCENARIOS = list(itertools.product((5, 10, 20), (5, 10, 20), (90, 100, 110)))
FIELDS = ("eligible", "wideChecks", "edgeChecks", "wideOnce", "edgeOnce")


def trial(m, initial, observations, fee_pct, off_pct, cap_pct):
    fee = max(1, (m * fee_pct + 50) // 100)
    unit = initial * (100 - off_pct) // 100
    cap = initial * cap_pct // 100
    low = (m * 3 + 3) // 4
    high = (m * 3 + 1) // 2
    wide = edges = 0
    for day, p in observations:
        if p > unit or p > cap:
            continue
        wide += 1
        allowed = p >= low or p + fee <= cap
        edges += allowed
        threshold = low if day in (18, 21, 24, 27) else high
        if p >= threshold or p + fee <= cap:
            require(allowed)
            return 1, wide, edges, int(wide == 1), int(edges == 1)
    return 0, wide, edges, 0, 0


@lru_cache(maxsize=65536)
def run_series(m, initial, values):
    return [trial(m, initial, values, *s) for s in SCENARIOS]


def measure(month):
    source = base.prior.wake
    catalog, days = source.load(month)
    stores = defaultdict(list)
    for i, p in days[0].items():
        stores[catalog[i][0]].append(p)
    middle = {k: int(median(prices)) for k, prices in stores.items()}
    rows = [[0] * 5 for _ in SCENARIOS]
    n = 0
    for group in source.carry.groups.assign(month, catalog, days[0]):
        for key, _ in group:
            n += 1
            start = days[0][key]
            obs = tuple(
                (day, values[key])
                for day, values in enumerate(days[1:], 16)
                if key in values and values[key] * 100 <= start * 95
            )
            if not obs:
                continue
            for row, counts in zip(
                rows, run_series(middle[catalog[key][0]], start, obs), strict=True
            ):
                for j, value in enumerate(counts):
                    row[j] += value
    run_series.cache_clear()
    print(month, n, flush=True)
    return {"registered": n, "rows": rows}


def combine(months):
    return [
        [sum(source["rows"][i][j] for source in months.values()) for j in range(5)]
        for i in range(len(SCENARIOS))
    ]


def verify(data):
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == data["plan"])
    require(
        data["fields"] == list(FIELDS)
        and data["conditions"] == [list(s) for s in SCENARIOS]
    )
    require(
        hashlib.sha256(base.OUT.read_bytes()).hexdigest() == data["base"] == base.PIN
    )
    ref = json.loads(base.OUT.read_bytes())["months"]
    require(
        set(data["months"]) == set(ref) and data["total"] == combine(data["months"])
    )
    for month, result in data["months"].items():
        prior = ref[month]["reduced"]
        require(
            result["registered"] == prior["registered"] and len(result["rows"]) == 27
        )
        for a, b, c, d, e in result["rows"]:
            require(0 <= d <= e <= a <= c <= b <= 14 * result["registered"])
        require(
            result["rows"][SCENARIOS.index((10, 10, 100))][:3]
            == [
                prior["eligible"],
                prior["arms"]["wide"]["now"][3],
                prior["arms"]["edges"]["now"][3],
            ]
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    parser.add_argument("--record", action="store_true")
    args = parser.parse_args()
    if args.replay or args.record:
        months = {month: measure(month) for month in sorted(base.prior.wake.SOURCES)}
        data = {
            "fields": list(FIELDS),
            "conditions": [list(s) for s in SCENARIOS],
            "plan": hashlib.sha256(PLAN.read_bytes()).hexdigest(),
            "base": base.PIN,
            "months": months,
            "total": combine(months),
        }
        verify(data)
        encoded = (json.dumps(data, separators=(",", ":")) + "\n").encode()
        if args.record:
            with OUT.open("xb") as out:
                out.write(encoded)
        require(OUT.read_bytes() == encoded)
    raw = OUT.read_bytes()
    data = json.loads(raw)
    verify(data)
    digest = hashlib.sha256(raw).hexdigest()
    print(digest)
    if not args.record:
        require(digest == PIN)
    for s, (a, b, c, d, e) in zip(SCENARIOS, data["total"], strict=True):
        print(
            *s,
            a,
            b,
            c,
            d,
            e,
            round(b / c, 2),
            round((b - a) / (c - a), 2) if c > a else "undefined",
        )


if __name__ == "__main__":
    main()
