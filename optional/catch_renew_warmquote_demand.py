"""Aggregate basket overlap under a hypothetical common cart refresh. No user IDs."""

import json
import re
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import date
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
from itertools import groupby, product
from math import gcd
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "artifacts/online-retail.zip"
OUT = ROOT / "results/measured/catch-renew-warmquote-demand.json"
PLAN = ROOT / "research/catch-renew-warmquote-demand-plan.ko.md"
SOURCE = {
    "sha256": "f5385cbb54bbebf7196389109c6b0621faab0c304e3702548165e71c84aede8b",
    "credit": "Chen, D. (2015). Online Retail. UCI Machine Learning Repository.",
    "doi": "https://doi.org/10.24432/C5BW33",
    "license": "https://creativecommons.org/licenses/by/4.0/",
    "changes": "UK invoice filtering, quantity and amount aggregation, simulated common lookup windows. No individual records.",
}
PLAN_PIN = "2632883833c5d1c70ef3703747d3ec74fb337de51f190a7f79035f292f216c50"
PIN = "72437da5e554182061f0c16672d0fd801335579412d9a57f07703cd6b0d09a96"
BOUNDS = OUT.with_name("catch-renew-warmquote-demand-bounds.json")
SECOND = "4073a7485dd63e6500853af2ef01a6a8193a2a524465bd090a2d05ff50f549e5"
DAY_MINUTES = 1440
WEEK = 7 * DAY_MINUTES
ORIGIN = (date(2011, 7, 4) - date(1899, 12, 30)).days * DAY_MINUTES
LENGTH = 22 * WEEK
WINDOWS = {
    "minute": 1,
    "hour": 60,
    "day": DAY_MINUTES,
    "week": WEEK,
    "four_weeks": 4 * WEEK,
    "all": LENGTH,
}
KINDS = ("basket", "only21", "subset21", "item", "sku", "popular25", "popular1")


def need(ok):
    if not ok:
        raise ValueError("Unverified demand aggregate")


def encode(data):
    return (json.dumps(data, sort_keys=True, separators=(",", ":")) + "\n").encode()


def source_rows(path):
    need(sha256(path.read_bytes()).hexdigest() == SOURCE["sha256"])
    with (
        ZipFile(path) as outer,
        ZipFile(BytesIO(outer.read("Online Retail.xlsx"))) as book,
    ):
        strings = [
            "".join(node.itertext())
            for node in ET.fromstring(book.read("xl/sharedStrings.xml"))
        ]
        with book.open("xl/worksheets/sheet1.xml") as source:
            for _, row in ET.iterparse(source, events=("end",)):
                if not row.tag.endswith("}row"):
                    continue
                fields = {}
                for cell in row:
                    col = cell.attrib["r"][0]
                    if col in "ABDEFH" and len(cell):
                        raw = cell[0].text
                        fields[col] = strings[int(raw)] if cell.get("t") == "s" else raw
                row.clear()
                if fields.get("A") == "InvoiceNo":
                    need(fields["D"] == "Quantity" and fields["F"] == "UnitPrice")
                    continue
                yield tuple(fields.get(k) for k in "ABDEFH")


def invoices(source):
    stats = Counter()
    orders = {}
    excluded = set()
    ordinary = re.compile("[0-9]{5}[A-Za-z]*")
    for key, sku, q, when, price, country in source:
        stats["source_rows"] += 1
        if not key or not re.fullmatch("[0-9]{6}", key):
            continue
        if (
            country != "United Kingdom"
            or not ordinary.fullmatch(sku or "")
            or int(q) <= 0
            or Decimal(price) <= 0
        ):
            excluded.add(key)
            continue
        qty = int(q)
        amount = Decimal(price) * 1000000
        value = round(amount)
        if amount != value:
            stats["price_rounding"] += 1
        stamp = round(float(when) * 86400)
        if stamp % 60:
            stats["nonminute_rows"] += 1
        minute = stamp // 60 - ORIGIN
        record = orders.setdefault(key, [minute, minute, {}])
        record[0] = min(minute, record[0])
        record[1] = max(minute, record[1])
        items = record[2]
        if sku in items:
            stats["merged_before_filter"] += 1
        units, total = items.get(sku, (0, 0))
        items[sku] = (units + qty, total + qty * value)
    train = Counter()
    evaluation = []
    for key, (start, end, items) in orders.items():
        if key in excluded:
            stats["mixed_excluded"] += 1
            continue
        if -26 * WEEK <= end < 0:
            stats["train"] += 1
            train.update(items.keys())
        elif 0 <= end < LENGTH:
            stats["different_minutes"] += int(start != end)
            stats["evaluate"] += 1
            stats["evaluate_items"] += len(items)
            evaluation.append((end, items))
    evaluation.sort(key=lambda r: r[0])
    rank = {
        sku: k
        for k, sku in enumerate(sorted(train, key=lambda sku: (-train[sku], sku)))
    }
    return evaluation, rank, dict(stats)


def requests(orders, rank, kind):
    need(kind in KINDS)
    for t, items in orders:
        if kind in ("basket", "only21", "subset21"):
            selected = items.keys()
            if kind != "basket":
                if kind == "only21" and len(items) != 2:
                    continue
                pick = []
                for n in [2, 1]:
                    choices = [s for s, (q, _) in items.items() if q == n]
                    if choices:
                        pick.append(
                            min(choices, key=lambda s: (rank.get(s, len(rank)), s))
                        )
                if len(pick) != 2:
                    continue
                selected = pick
            key = tuple(sorted((s, items[s][0]) for s in selected))
            yield t, key, sum(items[s][1] for s in selected)
        else:
            for sku, (q, value) in items.items():
                if kind == "sku":
                    div = gcd(q, value)
                    yield t, sku, (value // div, q // div)
                    continue
                top = {"popular25": 25, "popular1": 1}.get(kind)
                if not top or rank.get(sku, top) < top:
                    yield t, (sku, q), value


def group(rows, width):
    history = {}
    histogram = Counter()
    counts = Counter()
    totals = Counter()
    periods = []
    active = None

    def close():
        if not history:
            return
        batch = 0
        for prices in history.values():
            n = sum(prices.values())
            batch += n
            histogram[n] += 1
            counts["conflict_groups"] += len(prices) > 1
            counts["conflict_requests"] += n if len(prices) > 1 else 0
            counts["first_wrong"] += n - next(iter(prices.values()))
            counts["best_wrong"] += n - max(prices.values())
            counts["price_groups"] += len(prices)
        totals["requests"] += batch
        totals["groups"] += len(history)
        periods.append(
            {
                "period": active + 1,
                "requests": batch,
                "groups": len(history),
                "private": 0,
            }
        )
        history.clear()

    for t, key, value in rows:
        period = t // width
        if period != active:
            close()
            active = period
        prices = history.setdefault(key, {})
        prices[value] = prices.get(value, 0) + 1
    close()
    return {
        "histogram": sorted([k, v] for k, v in histogram.items()),
        **totals,
        **counts,
    }, periods


def weekly(periods, width):
    result = [
        {"period": i + 1, "requests": 0, "groups": 0, "private": 0} for i in range(22)
    ]
    for cell in periods:
        index = (cell["period"] - 1) * width // WEEK
        for key in ("requests", "groups"):
            result[index][key] += cell[key]
    return result


def candidate_sets(orders):
    for t, items in orders:
        left = [s for s, (q, _) in items.items() if q == 2]
        right = [s for s, (q, _) in items.items() if q == 1]
        if left and right:
            yield t, list(product(left, right))


def best_case(series, width):
    # Any pairwise disjoint family of choice sets needs distinct quotes.
    counts = Counter()
    maximum = 0
    for _, chunk in groupby(series, key=lambda row: row[0] // width):
        choices = [items for _, items in chunk]
        popularity = Counter(key for options in choices for key in options)
        maximum = max(maximum, max(popularity.values()))
        used = set()
        projected = set()
        for options in sorted(choices, key=len):
            if used.isdisjoint(options):
                used.update(options)
                counts["lower_groups"] += 1
            chosen = min(options, key=lambda key: (-popularity[key], key))
            projected.add(chosen)
            freq = popularity[chosen]
            counts["alone"] += freq == 1
            for m in (10, 100, 128):
                counts[f"possible_{m}"] += freq >= m
        counts["requests"] += len(choices)
        counts["hindsight_groups"] += len(projected)
    return {**counts, "maximum": maximum}


def raw(path=RAW):
    orders, rank, stats = invoices(source_rows(path))
    need(stats["source_rows"] == 541909)
    data = {"source": SOURCE, "plan": PLAN_PIN, "stats": stats, "groups": {}}
    extra = {"source": SOURCE, "base": PIN, "weekly_totals": {}}
    for kind in KINDS:
        cells = {}
        series = list(requests(orders, rank, kind))
        for name, width in WINDOWS.items():
            cell, periods = group(series, width)
            cells[name] = cell
            if name == "week" and kind in ("basket", "item"):
                data["weekly" if kind == "basket" else "weekly_item"] = periods
            if kind in ("basket", "item", "sku") and width <= WEEK:
                extra["weekly_totals"].setdefault(kind, {})[name] = weekly(
                    periods, width
                )
        data["groups"][kind] = cells
    choices = list(candidate_sets(orders))
    extra["combinations"] = sum(len(options) for _, options in choices)
    extra["pairs"] = {
        name: best_case(choices, width) for name, width in WINDOWS.items()
    }
    return data, extra


def estimate(cell):
    h = cell["histogram"]
    need(h and sorted(h) == h and len({n for n, c in h}) == len(h))
    need(all(type(x) is int and x > 0 for row in h for x in row))
    r = sum(n * v for n, v in h)
    g = sum(v for n, v in h)
    need(cell["requests"] == r and cell["groups"] == g)
    extra = cell["price_groups"] - g
    need(
        0
        <= cell["conflict_groups"]
        <= extra
        <= cell["best_wrong"]
        <= cell["first_wrong"]
        <= r - g
    )
    need(cell["conflict_groups"] * 2 <= cell["conflict_requests"] <= r)
    need(cell["first_wrong"] <= cell["conflict_requests"] - cell["conflict_groups"])
    occupied = sum(v * (1 - 0.9**n) for n, v in h)
    return {
        "requests": r,
        "groups": g,
        "factor": round(r / g, 6),
        "expected_tenth": round(0.1 * r / occupied, 6),
        "peak": h[-1][0],
        "first_wrong": cell["first_wrong"],
        "best_wrong": cell["best_wrong"],
        "price_groups": cell["price_groups"],
        "coverage": {
            str(k): sum(n * v for n, v in h if n >= k) for k in (10, 100, 128)
        },
    }


def analyze(data, extra):
    need(sha256(PLAN.read_bytes()).hexdigest() == data["plan"] == PLAN_PIN)
    need(data["source"] == extra["source"] == SOURCE and extra["base"] == PIN)
    need(data["stats"]["source_rows"] == 541909 and set(data["groups"]) == set(KINDS))
    groups = {}
    for kind in KINDS:
        cells = data["groups"][kind]
        need(set(cells) == set(WINDOWS))
        results = [estimate(cells[k]) for k in WINDOWS]
        need(len({v["requests"] for v in results}) == 1)
        for field in ("groups", "price_groups"):
            values = [v[field] for v in results]
            need(values == sorted(values, reverse=True))
        groups[kind] = dict(zip(WINDOWS, results, strict=True))
    need(set(extra["weekly_totals"]) == {"basket", "item", "sku"})
    for kind, periods in extra["weekly_totals"].items():
        need(set(periods) == {"minute", "hour", "day", "week"})
        for name, bins in periods.items():
            need([v["period"] for v in bins] == list(range(1, 23)))
            need(
                all(
                    v["private"] == 0 and 0 < v["groups"] <= v["requests"] for v in bins
                )
            )
            for field in ("requests", "groups"):
                need(sum(v[field] for v in bins) == groups[kind][name][field])
    need(data["weekly"] == extra["weekly_totals"]["basket"]["week"])
    need(data["weekly_item"] == extra["weekly_totals"]["item"]["week"])
    costs = {}
    for name in WINDOWS:
        basket = groups["basket"][name]
        item = groups["item"][name]
        sku = groups["sku"][name]
        need(basket["requests"] == data["stats"]["evaluate"])
        need(sku["requests"] == item["requests"] == data["stats"]["evaluate_items"])
        need(sku["groups"] <= item["groups"])
        costs[name] = {
            "item_per_basket": round(item["groups"] / basket["groups"], 6),
            "item_per_order": round(item["groups"] / basket["requests"], 6),
            "sku_per_basket": round(sku["groups"] / basket["groups"], 6),
            "item_cost_break_even": round(basket["groups"] / item["groups"], 6),
        }
        upper = extra["pairs"][name]
        need(upper["requests"] == groups["subset21"][name]["requests"])
        need(
            upper["alone"]
            <= upper["lower_groups"]
            <= min(upper["hindsight_groups"], groups["subset21"][name]["groups"])
        )
        need(upper["lower_groups"] * upper["maximum"] >= upper["requests"])
        need(
            0
            <= upper["possible_128"]
            <= upper["possible_100"]
            <= upper["possible_10"]
            <= upper["requests"] - upper["alone"]
        )
    return {
        "stats": data["stats"],
        "overlap": groups,
        "costs": costs,
        "pairs": extra["pairs"],
        "combinations": extra["combinations"],
        "max_pair_factor": {
            name: round(cell["requests"] / cell["lower_groups"], 6)
            for name, cell in extra["pairs"].items()
        },
    }


def frozen():
    def read(path, pin):
        b = path.read_bytes()
        need(sha256(b).hexdigest() == pin)
        return json.loads(b)

    return read(OUT, PIN), read(BOUNDS, SECOND)


if __name__ == "__main__":
    if sys.argv[1:] not in ([], ["--raw"]):
        sys.exit(
            "usage: python3 -B -S -m optional.catch_renew_warmquote_demand [--raw]"
        )
    saved = frozen()
    if sys.argv[1:]:
        rebuilt = raw()
        need(all(encode(a) == encode(b) for a, b in zip(saved, rebuilt, strict=True)))
    print(json.dumps(analyze(*saved), indent=2, sort_keys=True))
