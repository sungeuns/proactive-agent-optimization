"""Read pinned Consumer Council snapshots again. Never store product keys in the result."""

from collections import Counter, defaultdict
from datetime import date

from . import catch_renew_dailywatch_prices as hk

YEARS = (2024, 2025, 2026)
N = 61


def panel(folder, year):
    hk.need(year in YEARS)
    train = defaultdict(list)
    labels = {}
    seen = []
    counts = Counter()
    for day, rows in hk.csv_days(folder, f"{year}09"):
        seen.append(day.isoformat())
        for k, cell in hk.daily(rows, counts).items():
            if cell is None:
                continue
            identity, price, _ = cell
            if labels.setdefault(k, identity) != identity:
                labels[k] = None
            train[k].append(price)
    selected = {
        k: (hk.median_low(v), [None] * N)
        for k, v in train.items()
        if len(v) >= 24 and labels[k] is not None
    }
    test = Counter()
    days = []
    for month in (10, 11):
        for day, rows in hk.csv_days(folder, f"{year}{month}"):
            days.append(day.isoformat())
            pos = (day - date(year, 10, 1)).days
            for k, item in hk.daily(rows, test).items():
                if k not in selected or not item:
                    continue
                if item[0] != labels[k]:
                    test["identity_skips"] += 1
                    continue
                selected[k][1][pos] = item[1]
    values = [v for _, v in selected.values()]
    lengths = Counter()
    changes = Counter()
    skyline = Counter()
    for prices in values:
        span = n = 0
        peaks = []
        previous = None
        for p in prices:
            if p is None:
                span = n = 0
                peaks = []
            else:
                span += 1
                n += p != previous
                while peaks and peaks[-1] <= p:
                    peaks.pop()
                peaks.append(p)
                lengths[span] += 1
                changes[n] += 1
                skyline[len(peaks)] += 1
            previous = p
    meta = {
        "year": year,
        "september": dict(counts),
        "test": dict(test),
        "september_days": len(seen),
        "test_days": len(days),
        "registered": len(selected),
        "stores": len({k[0] for k in selected}),
        "usable_days": sum(lengths.values()),
        "unknown_days": N * len(selected) - sum(lengths.values()),
        "max_span": max(lengths),
        "max_changes_including_first": max(changes),
        "max_skyline": max(skyline),
        "long_paths": sum(v for k, v in changes.items() if k > 5),
    }
    return meta, list(selected.values())
