"""Counterfactual feasibility of shipping floors on Olist. Aggregate research only."""

import argparse
import json
from collections import Counter
from datetime import date
from pathlib import Path
from zipfile import ZipFile

from . import zone_history as source

OUT = source.ROOT / "results/measured/catch-renew-floor-history.json"
PIN = "626012aca9662b0604d5761cb07c76c70e292b2ac0d45f098ecd58f251cce098"
CREDIT = source.CREDIT | {
    "changes": "Selected delivered single-item orders, grouped by purchase month and compared simulated limits with observed prices and freight. Only aggregate counts retained."
}
CAPS = ("item99", "item95", "item90", "delivered95", "R25", "R50", "R100")
SEGMENTS = ("item95", "delivered95")
BANDS = ("to5", "to10", "to20", "over20")
ARMS = (
    "price",
    "seller",
    "state",
    "exact",
    "past",
    "last",
    "lastMinus2",
    "lastMinus5",
)
KNOWN = ARMS[:4]
CELLS = ("checks", "missed", "unknown", "overstated")
COUNTS = ("orders", "registered", "candidates", "eligible", "singleState")


def need(ok):
    if not ok:
        raise ValueError("Inconsistent shipping counterfactual")


def latest(book, key, day, value):
    # Only previously completed transactions can set a reference. Conflict on
    # the most recent purchase day invalidates it until a newer day arrives.
    prior, previous = book.get(key, (-1, None))
    if day > prior:
        book[key] = (day, value)
    elif day == prior and previous != value:
        book[key] = (day, None)


def lower(book, key, amount):
    book[key] = min(book.get(key, amount), amount)


def scenarios(orders):
    """Chronological references, and separately labeled hindsight comparators."""
    seller, state, size = {}, {}, Counter()
    for row in orders:
        month = date.fromordinal(row.day).isoformat()[:7]
        lower(seller, (month, row.seller), row.cost)
        key = (month, row.seller, row.state)
        lower(state, key, row.cost)
        size[key] += 1

    posted = sorted(orders, key=lambda r: r.delivered)
    prices, total, prior_min, prior_fee = {}, {}, {}, {}
    index = 0
    for row in sorted(orders, key=lambda r: r.day):
        while index < len(posted) and posted[index].delivered < row.day:
            old = posted[index]
            index += 1
            sku = (old.seller, old.product)
            zone = (*sku, old.state)
            latest(prices, sku, old.day, old.price)
            latest(total, zone, old.day, old.price + old.cost)
            latest(prior_fee, zone, old.day, old.cost)
            lower(prior_min, (old.seller, old.state), old.cost)
        sku = (row.seller, row.product)
        zone = (*sku, row.state)
        p = prices.get(sku, (0, None))[1]
        t = total.get(zone, (0, None))[1]
        last = prior_fee.get(zone, (0, None))[1]
        caps = [p * x // 100 if p else None for x in (99, 95, 90)]
        caps += [t * 95 // 100 if t else None, 2500, 5000, 10000]
        month = date.fromordinal(row.day).isoformat()[:7]
        key = (month, row.seller, row.state)
        fees = [
            0,
            seller[key[:2]],
            state[key],
            row.cost,
            prior_min.get(key[1:]),
            last,
            None if last is None else max(0, last - 200),
            None if last is None else max(0, last - 500),
        ]
        yield month, row.price, caps, fees, size[key] == 1


def blank():
    return dict.fromkeys(COUNTS, 0) | {k: dict.fromkeys(CELLS, 0) for k in ARMS}


def record(row, price, cap, fees, singleton):
    row["orders"] += 1
    if cap is None:
        return
    row["registered"] += 1
    if price > cap:
        return
    row["candidates"] += 1
    row["singleState"] += singleton
    cost = fees[3]
    eligible = price + cost <= cap
    row["eligible"] += eligible
    for name, fee in zip(ARMS, fees, strict=True):
        ask = fee is None or price + fee <= cap
        stat = row[name]
        stat["checks"] += ask
        stat["missed"] += eligible and not ask
        stat["unknown"] += fee is None
        stat["overstated"] += fee is not None and fee > cost


def compare(orders):
    months = {k: {} for k in CAPS}
    bands = {k: {b: {} for b in BANDS} for k in SEGMENTS}
    for month, price, caps, fees, singleton in scenarios(orders):
        for k, cap in zip(CAPS, caps, strict=True):
            panel = months[k]
            if month not in panel:
                panel[month] = blank()
            record(panel[month], price, cap, fees, singleton)
            if k in SEGMENTS and cap is not None and price <= cap:
                band = BANDS[
                    sum(cap - price > threshold for threshold in (500, 1000, 2000))
                ]
                panel = bands[k][band]
                if month not in panel:
                    panel[month] = blank()
                record(panel[month], price, cap, fees, singleton)
    return months, bands


def summarize(months):
    total = blank()
    for row in months.values():
        for k in COUNTS:
            total[k] += row[k]
        for k in ARMS:
            for field in CELLS:
                total[k][field] += row[k][field]
    # Require 100 price-only candidates and at least one eligible outcome.
    # A zero-eligible month isn't evidence of preserving an opportunity.
    large = [r for r in months.values() if r["candidates"] >= 100]
    valid = [r for r in large if r["eligible"]]
    hits = {}
    for name in ARMS:
        hits[name] = [
            sum(
                not r[name]["missed"] and r["candidates"] >= factor * r[name]["checks"]
                for r in valid
            )
            for factor in (10, 100)
        ]
    return {"total": total, "large": len(large), "tested": len(valid), "hits": hits}


def audit_row(row):
    need(set(row) == set(COUNTS + ARMS))
    need(all(type(row[k]) is int and row[k] >= 0 for k in COUNTS))
    n, e = row["candidates"], row["eligible"]
    need(row["orders"] >= row["registered"] >= n >= e and row["singleState"] <= n)
    for k in ARMS:
        r = row[k]
        need(set(r) == set(CELLS))
        need(all(type(v) is int and 0 <= v <= n for v in r.values()))
        c, m, u, o = (r[key] for key in CELLS)
        need(e - m <= c <= n - m and m <= min(e, o) and u <= c and u + o <= n)
        if k in KNOWN:
            need(m == u == o == 0)
    need(n == row["price"]["checks"] >= row["seller"]["checks"])
    need(
        row["seller"]["checks"] >= row["state"]["checks"] >= row["exact"]["checks"] == e
    )
    need(row["state"]["checks"] <= n - row["singleState"] + e)
    for a, b in (("last", "lastMinus2"), ("lastMinus2", "lastMinus5")):
        for field in CELLS:
            x, y = row[a][field], row[b][field]
            need(
                x == y
                if field == "unknown"
                else x <= y
                if field == "checks"
                else x >= y
            )
    need(row["past"]["unknown"] <= row["last"]["unknown"])


def audit(doc):
    need(
        set(doc)
        == {"credit", "source", "counts", "months", "summary", "bands", "segments"}
    )
    need(doc["credit"] == CREDIT and doc["source"] == source.ZIP_SHA)
    need(source.digest(source.OUT) == source.PIN)
    need(doc["counts"] == json.loads(source.OUT.read_bytes())["counts"])
    months = doc["months"]
    need(set(months) == set(doc["summary"]) == set(CAPS))
    for k, panel in months.items():
        need(set(panel) == set(months["item95"]))
        for month, row in panel.items():
            need(date.fromisoformat(month + "-01").isoformat()[:7] == month)
            audit_row(row)
            need(row["orders"] == months["item95"][month]["orders"])
            if k.startswith("R"):
                need(row["orders"] == row["registered"])
        need(summarize(panel) == doc["summary"][k])
        need(doc["summary"][k]["total"]["orders"] == doc["counts"]["outcomes"]["used"])
    for m in months["item95"]:
        for a, b in (
            ("item90", "item95"),
            ("item95", "item99"),
            ("R25", "R50"),
            ("R50", "R100"),
        ):
            lo, hi = months[a][m], months[b][m]
            need(lo["registered"] == hi["registered"])
            need(all(lo[k]["checks"] <= hi[k]["checks"] for k in ARMS))
    need(set(doc["bands"]) == set(doc["segments"]) == set(SEGMENTS))
    for k, bands in doc["bands"].items():
        need(set(bands) == set(doc["segments"][k]) == set(BANDS))
        for band, panel in bands.items():
            need(summarize(panel) == doc["segments"][k][band])
            need(set(panel) <= set(months[k]))
            for row in panel.values():
                audit_row(row)
                need(row["orders"] == row["candidates"] > 0)
        for m, row in months[k].items():
            by_band = {b: p[m] for b, p in bands.items() if m in p}
            check = summarize(by_band)["total"]
            need(
                check
                == row | {"registered": row["candidates"], "orders": row["candidates"]}
            )


def replay(cache):
    need(source.digest(cache) == source.ZIP_SHA)
    with ZipFile(cache) as archive:
        need(len(set(archive.namelist())) == len(archive.namelist()))
        orders, counts = source.purchase_rows(
            *(source.read(archive, k) for k in source.HEADERS)
        )
    months, bands = compare(orders)
    doc = {
        "credit": CREDIT,
        "source": source.ZIP_SHA,
        "counts": counts,
        "months": months,
        "summary": {k: summarize(v) for k, v in months.items()},
        "bands": bands,
        "segments": {
            k: {b: summarize(p) for b, p in v.items()} for k, v in bands.items()
        },
    }
    audit(doc)
    return doc


def verified():
    need(source.digest(OUT) == PIN)
    data = json.loads(OUT.read_bytes())
    audit(data)
    return data


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--replay", action="store_true")
    parser.add_argument("--cache", type=Path, default=source.SOURCE)
    args = parser.parse_args()
    doc = verified()
    if args.replay:
        need(doc == replay(args.cache))
    x = doc["summary"]["item95"]
    print(
        "Olist",
        x["total"]["candidates"],
        x["total"]["eligible"],
        x["tested"],
        x["hits"]["exact"],
    )


if __name__ == "__main__":
    main()
