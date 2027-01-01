"""Combine historical rank exposures with fully synthetic bulletin widths."""

import argparse
import csv
import gzip
import hashlib
import json
from collections import Counter, defaultdict
from functools import cache
from pathlib import Path

from tools import digest

from . import digest_demand as dd
from . import pool_interest as p

WIDTH = 384
LIMITS = (4000, 20000)
FILE = dd.OUT.with_name("digest-demand-layout.json")


@cache
def template(width, layout):
    doc = {
        "until": "2031-06-04T18:04:05Z",
        "offers": [[f"LAB-{i:03}", 100000] for i in range(1, width + 1)],
    }
    return digest.render(doc, layout)


@cache
def seen(width, layout, limit):
    data = digest.inspect(template(width, layout), layout, limit)
    p.require(list(data) == [f"LAB-{i:03}" for i in range(1, len(data) + 1)])
    return len(data)


def fit(layout, limit):
    # Demand that all bytes fit, not only the leading summary.
    left, right = 1, WIDTH + 1
    while right - left > 1:
        n = (left + right) // 2
        if len(template(n, layout)) <= limit:
            left = n
        else:
            right = n
    p.require(len(template(left, layout)) <= limit)
    return left


def ranks(path, month):
    """Independent second pass. Build per-product visitor sets to cross-check the panel."""
    p.require(hashlib.sha256(path.read_bytes()).hexdigest() == dd.CHECKSUMS[month])
    ym = (
        month[:4]
        + "-"
        + {"Oct": "10", "Nov": "11", "Dec": "12", "Jan": "01", "Feb": "02"}[month[5:]]
    )
    by_date = [{} for _ in range(28)]
    views = Counter()
    first = {}
    returns = defaultdict(set)
    bought = set()
    with gzip.open(path, "rt", encoding="utf8", newline="") as stream:
        reader = csv.reader(stream)
        p.require(next(reader) == p.HEADER.split(","))
        for stamp, kind, item, _, _, _, raw, user, _ in reader:
            if stamp[:7] != ym or not 2 <= int(stamp[8:10]) <= 29:
                continue
            day = int(stamp[8:10]) - 2
            if day < 14 and kind == "purchase":
                bought.add((int(item), int(user)))
            if kind != "view":
                continue
            sku = int(item)
            price = p.cents(raw)
            rows = by_date[day]
            if rows.setdefault(sku, price) != price:
                rows[sku] = 0
            if day < 14:
                u = int(user)
                views[sku] += 1
                if first.setdefault((sku, u), day) != day:
                    returns[sku].add(u)
    base = {}
    for d in by_date[:14]:
        base.update(d)
    weights = {}
    for sku, owners in returns.items():
        if base.get(sku):
            weights[sku] = sum((sku, u) not in bought for u in owners)
    by_day = []
    for d in by_date[14:]:
        hits = [s for s, v in d.items() if v and 100 * v <= 95 * base.get(s, 0)]
        by_day.append(
            (
                [weights.get(s, 0) for s in sorted(hits)],
                [weights.get(s, 0) for s in sorted(hits, key=lambda s: (-views[s], s))],
            )
        )
        for s in hits:
            del base[s]
    return sum(weights.values()), by_day


def layout_counts(days, layout, limit):
    rows = fit(layout, limit)
    report = {
        "visible": seen(WIDTH, layout, limit),
        "fit": rows,
        "messages": 0,
        "complete": 0,
        "fit_messages": 0,
        "body_bytes": 0,
        "fit_bytes": 0,
        "id": 0,
        "popular": 0,
        "id_first": 0,
        "popular_first": 0,
    }
    for numeric, popular in days:
        p.require(len(numeric) == len(popular) and sum(numeric) == sum(popular))
        for i in range(0, len(numeric), WIDTH):
            n = min(WIDTH, len(numeric) - i)
            visible = seen(n, layout, limit)
            length = len(template(n, layout))
            report["messages"] += 1
            report["complete"] += int(length <= limit)
            report["body_bytes"] += length
            for name, weights in (("id", numeric), ("popular", popular)):
                hits = sum(weights[i : i + visible])
                report[name] += hits
                if not i:
                    report[name + "_first"] += hits
        for i in range(0, len(numeric), rows):
            n = min(rows, len(numeric) - i)
            length = len(template(n, layout))
            p.require(length <= limit and seen(n, layout, limit) == n)
            report["fit_messages"] += 1
            report["fit_bytes"] += length
    return report


def compare(days, stats):
    p.require([len(rows) for rows, _ in days] == stats["store"]["new_by_day"])
    p.require(
        sum(sum(rows) for rows, _ in days)
        == stats["repeat"]["active_user_days"]["items"]
    )
    for cap in dd.CAPS:
        saved = stats["repeat"]["capacity"][str(cap)]
        for i, order in enumerate(("catalog", "popular")):
            p.require(sum(sum(d[i][:cap]) for d in days) == saved[order])
    return {
        str(cap): {
            layout: layout_counts(days, layout, cap) for layout in digest.FORMATS
        }
        for cap in LIMITS
    }


def check(sets, primary):
    p.require(sets.keys() == primary.keys())
    for month, records in sets.items():
        ref = primary[month]
        targets = ref["repeat"]["active_user_days"]["items"]
        sizes = ref["store"]["new_by_day"]
        p.require(set(records) == {str(n) for n in LIMITS})
        for key, layouts in records.items():
            limit = int(key)
            p.require(set(layouts) == set(digest.FORMATS))
            for layout, r in layouts.items():
                p.require(
                    r["fit"]
                    == fit(layout, limit)
                    <= r["visible"]
                    == seen(WIDTH, layout, limit)
                )
                p.require(r["messages"] == sum((n + WIDTH - 1) // WIDTH for n in sizes))
                m = r["fit"]
                p.require(r["fit_messages"] == sum((n + m - 1) // m for n in sizes))
                p.require(
                    r["body_bytes"] <= r["fit_bytes"] <= limit * r["fit_messages"]
                )
                p.require(r["complete"] <= r["messages"] <= r["fit_messages"])
                for order in ("id", "popular"):
                    p.require(0 <= r[order + "_first"] <= r[order] <= targets)
                    if r["visible"] >= min(WIDTH, max(sizes)):
                        p.require(r[order] == targets)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--archives", type=Path)
    cli.add_argument("--save", action="store_true")
    args = cli.parse_args()
    if args.save and not args.archives:
        cli.error("--save requires --archives")
    source = json.loads(dd.OUT.read_bytes())
    dd.check(source)
    if args.archives:
        sets = {}
        for month in dd.CHECKSUMS:
            n, days = ranks(args.archives / f"{month}.csv.gz", month)
            p.require(n == source[month]["repeat"]["users"]["items"])
            sets[month] = compare(days, source[month])
            print(month, "verified", flush=True)
    else:
        sets = json.loads(FILE.read_bytes())
    check(sets, source)
    if args.save:
        FILE.write_bytes(dd.render(sets))
    else:
        p.require(FILE.read_bytes() == dd.render(sets))
    print("Verified bulletin widths and activity weights")
