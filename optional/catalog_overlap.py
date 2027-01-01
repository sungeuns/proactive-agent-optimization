"""Estimate customer overlap for hypothetical public catalog reads. Aggregate only."""

import argparse
import hashlib
import json
import re
from collections import Counter, defaultdict
from datetime import date
from io import BytesIO
from math import fsum
from zipfile import ZipFile

from .retail import ARCHIVE, ORIGIN, ROOT, SHA256

REPORT = ROOT / "results/catalog-overlap.json"
START = date(2011, 7, 1)
STOP = date(2011, 12, 1)
DAYS = (STOP - START).days
THRESHOLDS = (28, 38, 100)
WINDOWS = {"minute": 1, "hour": 60, "day": 1440, "week": 10080}
METHODS = ("sku", "code100", "popular100", "append100", "country")
SCENARIOS = ((100, 1), (10, 1), (100, 12), (10, 12))


def source():
    from openpyxl import load_workbook

    if hashlib.sha256(ARCHIVE.read_bytes()).hexdigest() != SHA256:
        raise ValueError("Expected UCI Online Retail")
    with ZipFile(ARCHIVE) as archive:
        book = load_workbook(
            BytesIO(archive.read("Online Retail.xlsx")), read_only=True
        )
    try:
        rows = book["Online Retail"].values
        if next(rows) != (
            "InvoiceNo",
            "StockCode",
            "Description",
            "Quantity",
            "InvoiceDate",
            "UnitPrice",
            "CustomerID",
            "Country",
        ):
            raise ValueError("Unknown workbook columns")
        yield from rows
    finally:
        book.close()


def select(rows):
    counts = Counter()
    seen = set()
    invoices = set()
    names = defaultdict(set)
    observations = []
    for invoice, sku, _, qty, stamp, price, customer, country in rows:
        counts["rows"] += 1
        sku = str(sku)
        if (
            str(invoice).upper().startswith("C")
            or qty <= 0
            or price <= 0
            or not re.fullmatch("[0-9]{5}[A-Za-z]*", sku)
        ):
            continue
        key = (str(invoice), sku)
        if key in seen:
            continue
        seen.add(key)
        counts["invoice_sku"] += 1
        day = (stamp.date() - START).days
        if stamp.date() < ORIGIN.date():
            raise ValueError("Before source origin")
        if day >= DAYS:
            counts["after"] += 1
            continue
        train = day < 0
        if customer is None:
            counts["anonymous_train" if train else "anonymous_test"] += 1
            continue
        if not country or int(customer) != customer:
            raise ValueError("Malformed region or buyer")
        counts["known_train" if train else "known_test"] += 1
        if train:
            names[sku].add(customer)
        if day >= -28:
            first = invoice not in invoices
            invoices.add(invoice)
            observations.append(
                (
                    day * 1440 + stamp.hour * 60 + stamp.minute,
                    country,
                    int(customer),
                    sku,
                    first,
                )
            )
    counts["train_skus"] = len(names)
    test = [r for r in observations if r[0] >= 0]
    counts["test_customers"] = len({r[2] for r in test})
    counts["test_first_lines"] = sum(r[4] for r in test)
    counts["new_code_lines"] = sum(r[3] not in names for r in test)
    counts["new_codes"] = len({r[3] for r in test if r[3] not in names})
    return dict(counts), {sku: len(ids) for sku, ids in names.items()}, observations


def partition(train, method, width=100, events=()):
    if method == "sku":
        return lambda sku: sku
    if method == "country":
        return lambda sku: None
    if method not in ("code100", "popular100", "append100"):
        raise ValueError("Unknown catalog")
    keys = (
        sorted(train)
        if method == "code100"
        else sorted(train, key=lambda sku: (-train[sku], sku))
    )
    pages = {sku: i // width for i, sku in enumerate(keys)}
    if method == "append100":
        # Freeze old positions, append on first sight, break minute ties by code.
        arrivals = sorted({(t, sku) for t, _, _, sku, _ in events if sku not in train})
        for _, sku in arrivals:
            pages.setdefault(sku, len(pages) // width)
    # Unseen SKUs stay on separate pages. They cannot collide with integer page IDs.
    return lambda sku: pages.get(sku, sku)


def peaks(members):
    """Input contains unique (...scope, buyer) tuples."""
    return Counter(Counter(row[:-1] for row in members).values())


def occupancy(hist, percent, phases):
    # One Bernoulli draw per buyer and one uniform phase if they participate.
    p = percent / 100
    occupied = fsum(
        freq * phases * (1 - (1 - p / phases) ** n) for n, freq in hist.items()
    )
    return round(p * sum(n * freq for n, freq in hist.items()) / occupied, 4)


def expected_large_groups(hist, percent, phases):
    """Expected number of occupied phases with at least k readers (binomial tail)."""
    p = percent / (100 * phases)
    # State i stores P(i readers in this phase); the last state collects the tail.
    dist = [1.0] + [0.0] * max(THRESHOLDS)
    result = Counter()
    for n in range(1, max(hist) + 1):
        dist[-1] += p * dist[-2]
        for i in range(len(dist) - 2, 0, -1):
            dist[i] += p * (dist[i - 1] - dist[i])
        dist[0] *= 1 - p
        if n in hist:
            for k in THRESHOLDS:
                result[str(k)] += hist[n] * phases * fsum(dist[k:])
    return {k: round(v, 6) for k, v in result.items()}


def stats(hist):
    groups = sum(hist.values())
    total = sum(n * f for n, f in hist.items())
    if not groups:
        raise ValueError("Empty panel")
    return {
        "groups": groups,
        "memberships": total,
        "max": max(hist),
        "singletons": hist[1],
        "factor": round(total / groups, 4),
        "at_least": {
            str(k): {
                "groups": sum(f for n, f in hist.items() if n >= k),
                "memberships": sum(n * f for n, f in hist.items() if n >= k),
            }
            for k in THRESHOLDS
        },
    }


def fixed(events, span):
    keys = {
        (minute // span, country, page, buyer)
        for minute, country, page, buyer in events
        if minute >= 0
    }
    return stats(peaks(keys))


def standing(events, span, days=DAYS):
    buckets = defaultdict(set)
    for minute, country, page, buyer in events:
        buckets[minute // 1440].add((country, page, buyer))
    hist = Counter()
    daily = []
    for day in range(days):
        active = set().union(*(buckets[d] for d in range(day - span, day)))
        sample = peaks(active)
        if sample:
            daily.append(sum(n * f for n, f in sample.items()) / sum(sample.values()))
            hist.update(sample)
    return {
        **stats(hist),
        "nonempty_days": len(daily),
        "daily_range": [round(min(daily), 4), round(max(daily), 4)],
        "expected_factor": {
            f"p{p}_slots{q}": occupancy(hist, p, q) for p, q in SCENARIOS
        },
        "expected_groups_at_least": {
            f"p{p}_slots{q}": expected_large_groups(hist, p, q) for p, q in SCENARIOS
        },
    }


def summarize(cells):
    return {
        "fixed": {k: fixed(cells, w) for k, w in WINDOWS.items()},
        "prior_days": {str(d): standing(cells, d) for d in (1, 7, 28)},
    }


def run(rows):
    counts, train, events = select(rows)
    report = {
        "source": "10.24432/C5BW33",
        "archive_sha256": SHA256,
        "counts": counts,
        "start": START.isoformat(),
        "stop_exclusive": STOP.isoformat(),
        "methods": {},
    }
    for name in METHODS:
        page = partition(train, name, events=events)
        panels = {}
        for label, first in (("all", False), ("first", True)):
            cells = [
                (t, c, page(sku), b)
                for t, c, b, sku, is_first in events
                if is_first or not first
            ]
            panels[label] = summarize(cells)
            if name == "popular100":
                top = [r for r in cells if r[1] == "United Kingdom" and r[2] == 0]
                if any(r[0] >= 0 for r in top):
                    report.setdefault("uk_first_popularity_page", {})[label] = (
                        summarize(top)
                    )
        report["methods"][name] = panels
    return report


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--save", action="store_true")
    args = cli.parse_args()
    result = run(source())
    if result["counts"]["rows"] != 541909 or result["counts"]["invoice_sku"] != 517256:
        raise ValueError("Input selection mismatch")
    encoded = (json.dumps(result, sort_keys=True, indent=2) + "\n").encode()
    if args.save:
        REPORT.write_bytes(encoded)
    elif REPORT.read_bytes() != encoded:
        raise SystemExit("Catalog overlap differs")
    print(result["counts"])
