"""Local offline audit of incomplete price histories. No identifiers in recorded output."""

import argparse
import csv
import json
from collections import Counter, defaultdict
from pathlib import Path

from . import catch_renew_retention as retention

cal, h, check, encode = retention.cal, retention.h, retention.check, retention.encode
PLAN = cal.PLAN.with_name("catch-renew-ambiguity-plan.ko.md")
FILE = cal.FILE.with_name("catch-renew-ambiguity.json")
PIN = "a9e901ff033464655fe23ded23d926e1a3d958767de5aaeea7a901d93e7cba25"
RESULT = "08c3b1f6e8e30753f266e4053e4e41e0bed5e6d5468332a0d0e9c72402650c2c"
CAUSES = (
    "absent",
    "conflict",
    "free",
    "currency",
    "number",
    "price_range",
    "percent_range",
    "equal_positive",
    "lower_zero",
)
LABELS = ("hit", "outside", "unknown")


def reason(rows):
    """Exclusive primary cause per product-market-file. Price-only fallback for label conflicts."""
    if not rows:
        return "absent", 0
    if len(set(rows)) > 1:
        return "conflict", 0
    cc, cur, reg, sale, pct, free = rows[0]
    if free != "0":
        return "free", 0
    if cur != cal.source.REGIONS[cc]:
        return "currency", 0
    if not all(v.isascii() and v.isdecimal() for v in (reg, sale, pct)):
        return "number", 0
    normal, unit, percent = int(reg), int(sale), int(pct)
    if not 0 < unit <= normal:
        return "price_range", 0
    if percent > 100:
        return "percent_range", 0
    if normal == unit and percent > 0:
        return "equal_positive", -unit
    if unit < normal and percent == 0:
        return "lower_zero", unit
    raise ValueError("Unexpected valid observation")


def investigate(lab, files, cases, panel):
    gaps = defaultdict(Counter)
    for key, a, b in cases:
        for i in range(a + 1, b):
            if panel[key][i] == 0:
                gaps[i][key] += 1
    cells = dict.fromkeys(CAUSES, 0)
    weighted = dict.fromkeys(CAUSES, 0)
    fallback = {}
    for i, requests in gaps.items():
        manifest = files[i]
        path = lab.DATA / Path(manifest["path"]).name
        check(
            path.stat().st_size == manifest["size"]
            and cal.digest(path) == manifest["sha256"]
        )
        records = defaultdict(list)
        with path.open(encoding="utf8", newline="") as stream:
            reader = csv.reader(stream)
            check(next(reader) == cal.source.HEADER)
            for app, cc, cur, reg, sale, pct, free in reader:
                key = int(app) * 8 + cal.source.INDEX[cc]
                if key in requests:
                    records[key].append((cc, cur, reg, sale, pct, free))
        for key, count in requests.items():
            cause, value = reason(records[key])
            cells[cause] += 1
            weighted[cause] += count
            fallback[key, i] = value
    sensitivity = {"same_normal": 0, "same_selection": 0, **dict.fromkeys(LABELS, 0)}
    for key, a, b in cases:
        original = panel[key]
        altered = [fallback.get((key, i), original[i]) for i in range(a, b + 1)]
        before = max((i for i in range(a + 1, b) if original[i] < 0), default=None)
        after = max((i for i in range(a + 1, b) if altered[i - a] < 0), default=None)
        sensitivity["same_normal"] += before == after
        sensitivity["same_selection"] += h.seller(original, a, b) == h.seller(
            altered, 0, b - a
        )
        sensitivity[h.label(altered, 0, b - a)] += 1
    return {
        "windows": len(cases),
        "products": len({key // 8 for key, a, b in cases}),
        "markets": len({key % 8 for key, a, b in cases}),
        "product_markets": len({key for key, a, b in cases}),
        "date_pairs": len({(a, b) for key, a, b in cases}),
        "files": len(gaps),
        "cells": cells,
        "weighted": weighted,
        "posthoc_price_only": sensitivity,
    }


def update(state, rows, t):
    """All public keys, with no access to enrollment, the grading panel or any future file."""
    for key in state.keys() - rows.keys():
        _, stamp, price = state[key]
        state[key] = (t, stamp, price)
    for key, value in rows.items():
        gap, stamp, price = state.get(key, (0, 0, 0))
        if value < 0:
            state[key] = (gap, t, -value)
        elif not value:
            state[key] = (t, stamp, price)
        elif key not in state:
            state[key] = (0, 0, 0)


def decide(summary, registered, reviewed, current):
    gap, stamp, price = summary
    check(
        all(type(n) is int for n in (gap, stamp, price, registered, reviewed, current))
    )
    check(registered not in (gap, stamp))
    check(
        0 < registered < reviewed
        and 0 <= gap < reviewed
        and 0 <= stamp < reviewed
        and current > 0
    )
    check((stamp == price == 0) or (stamp > 0 and price > 0 and gap != stamp))
    witness = stamp > max(gap, registered) and price > current
    return ("unknown" if gap > registered else "hit" if witness else "outside"), witness


def empty():
    return {
        name: dict.fromkeys(LABELS, 0) for name in ("reference", "strict", "witness")
    }


def extract(lab):
    panel, pairs, audit = h.load_panel(lab)
    files = lab.metadata()
    times = [cal.stamp(f["end"]) for f in files]
    regions = {cc: {band: empty() for band in retention.BANDS} for cc in cal.MARKETS}
    starts = defaultdict(list)
    for a, b, _ in pairs:
        starts[b].append(a)
    cases = []
    state = {}
    control = Counter(rows=0, invalid=0, repeated=0)
    # Independent public stream. No padding from load_panel before a product's first registration.
    for i, f in enumerate(files):
        rows = cal.read(f, control, lab.DATA)
        update(state, rows, times[i])
        if i not in starts:
            continue
        for key, values in panel.items():
            if values[i] <= 0:
                continue
            check(rows[key] == values[i])
            for a in starts[i]:
                if values[a] <= 0:
                    continue
                label, selected = decide(state[key], times[a], times[i], rows[key])
                truth = h.label(values, a, i)
                check(label == truth and selected == h.seller(values, a, i))
                band = "same" if values[a] == values[i] else "different"
                cell = regions[cal.MARKETS[key % 8]][band]
                cell["reference"][truth] += 1
                cell["strict"][truth] += label == "hit"
                cell["witness"][truth] += selected
                if truth == "unknown":
                    cases.append((key, a, i))
    check(dict(control) == audit)
    return {
        "audit": audit,
        "regions": regions,
        "gaps": investigate(lab, files, cases, panel),
    }


def replay():
    check(cal.digest(PLAN) == PIN)
    return {
        "plan": PIN,
        "panels": {name: extract(lab) for name, lab in h.PANEL.items()},
    }


def validate_gaps(gaps, prior):
    bounds = {
        "windows": prior["reference"]["unknown"],
        "products": prior["reference"]["unknown"],
        "markets": len(cal.MARKETS),
        "product_markets": prior["reference"]["unknown"],
        "date_pairs": len(cal.PAIRS),
        "files": 140,
    }
    check(
        type(gaps) is dict
        and set(gaps) == {*bounds, "cells", "weighted", "posthoc_price_only"}
    )
    n = prior["reference"]["unknown"]
    for name, cap in bounds.items():
        h.integer(gaps[name], int(n > 0), cap if n else 0)
    check(gaps["windows"] == n)
    check(
        gaps["products"]
        <= gaps["product_markets"]
        <= gaps["products"] * gaps["markets"]
    )
    check(n <= gaps["product_markets"] * gaps["date_pairs"])
    for field in ("cells", "weighted"):
        check(type(gaps[field]) is dict and set(gaps[field]) == set(CAUSES))
        for value in gaps[field].values():
            h.integer(value, 0, n * 138)
    count = sum(gaps["cells"].values())
    check(
        max(gaps["product_markets"], gaps["files"])
        <= count
        <= gaps["product_markets"] * gaps["files"]
    )
    check(n <= sum(gaps["weighted"].values()))
    for name in CAUSES:
        number = gaps["cells"][name]
        check(number <= gaps["weighted"][name] <= gaps["date_pairs"] * number)
    estimated = gaps["posthoc_price_only"]
    check(
        type(estimated) is dict
        and set(estimated) == {*LABELS, "same_selection", "same_normal"}
    )
    for value in estimated.values():
        h.integer(value, 0, n)
    check(sum(estimated[k] for k in LABELS) == n)


def report(doc):
    check(
        type(doc) is dict
        and set(doc) == {"plan", "panels"}
        and doc["plan"] == cal.digest(PLAN) == PIN
    )
    check(doc["panels"].keys() == h.PANEL.keys())
    retention.verify()
    earlier = json.loads(retention.FILE.read_bytes())["panels"]
    results = {}
    for name, panel in doc["panels"].items():
        check(type(panel) is dict and set(panel) == {"regions", "audit", "gaps"})
        check(encode(panel["audit"]) == encode(earlier[name]["audit"]))
        regions = panel["regions"]
        check(type(regions) is dict and set(regions) == set(cal.MARKETS))
        for cc, bands in regions.items():
            check(type(bands) is dict and set(bands) == set(retention.BANDS))
            for band, cell in bands.items():
                ref = earlier[name]["regions"][cc][band]
                normal = ref["methods"]["latest_normal"]
                expected = {
                    "reference": {
                        "hit": ref["eligible"],
                        "outside": ref["outside"],
                        "unknown": ref["unknown"],
                    },
                    "strict": {"hit": ref["eligible"], "outside": 0, "unknown": 0},
                    "witness": {k: normal[k] for k in LABELS},
                }
                check(encode(cell) == encode(expected))
        totals = retention.totals(list(regions.values()))
        validate_gaps(panel["gaps"], totals["both"])
        check(
            panel["gaps"]["markets"]
            == sum(
                any(cell["reference"]["unknown"] for cell in bands.values())
                for bands in regions.values()
            )
        )
        results[name] = {**totals, "gaps": panel["gaps"]}
    results["overall"] = cal.combine([row["both"] for row in results.values()])
    return results


def verify():
    check(cal.digest(FILE) == RESULT)
    return report(json.loads(FILE.read_bytes()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    summary = verify()
    if args.replay:
        check(encode(replay()) == FILE.read_bytes())
    print(json.dumps(summary, sort_keys=True))
