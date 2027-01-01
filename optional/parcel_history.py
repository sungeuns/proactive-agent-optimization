"""Aggregate recorded freight and hypothetical budget decisions from local Olist files."""

import argparse
import csv
import hashlib
import io
import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from fractions import Fraction
from itertools import pairwise
from pathlib import Path
from zipfile import ZipFile, is_zipfile

OUT = Path(__file__).resolve().parents[1] / "results/parcel-history.json"
SOURCE = "https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce"
LICENSE = "https://creativecommons.org/licenses/by-nc-sa/4.0/"
SHA = {
    "olist_orders_dataset.csv": "8df58ef3d2d7e9944010f7beecd9b75367f5588ec6e3c91cec19ae3345ef9ecf",
    "olist_order_items_dataset.csv": "0bc4d068c4fe38cbb01bd90e8746e3c613fe7b4baef75fab7b0e329701c3e279",
    "olist_order_payments_dataset.csv": "4f713964f2815dbbaa40b9488268c55aac3627bfce5aa96cf58d1f3616de3cc0",
}
BUDGETS = (25, 50, 100, 150, 200, 300, 500)
CUTS = (5, 10, 20)


def require(ok):
    if not ok:
        raise ValueError("Unexpected Olist data or inconsistent comparison")


def rows(path, name):
    # Kaggle offers individual compressed CSVs as well as the full archive.
    # Read only the three required tables, never extract the archive.
    member = path
    if path.is_dir():
        member = path / name
        if not member.is_file():
            member = path / (name + ".zip")
    if is_zipfile(member):
        with ZipFile(member) as archive:
            require(archive.namelist().count(name) == 1)
            require(archive.getinfo(name).file_size <= 20_000_000)
            data = archive.read(name)
    else:
        require(member.stat().st_size <= 20_000_000)
        data = member.read_bytes()
    require(hashlib.sha256(data).hexdigest() == SHA[name])
    yield from csv.DictReader(
        io.TextIOWrapper(io.BytesIO(data), encoding="utf8", newline="")
    )


def money(text):
    require(re.fullmatch(r"[0-9]+(?:\.[0-9]{1,2})?", text))
    return int(Decimal(text) * 100)


@dataclass(frozen=True)
class Sale:
    key: tuple
    at: datetime
    price: int
    freight: int
    payment: int

    @property
    def total(self):
        return self.price + self.freight


def join(orders, items, payments):
    """One item row per order, independent of the number of payment records."""
    ledger = {}
    for row in orders:
        k = row["order_id"]
        require(k and k not in ledger)
        ledger[k] = (
            row["order_status"],
            row["order_purchase_timestamp"],
            bool(row["order_delivered_customer_date"]),
        )
    seq = Counter()
    unique = {}
    for row in items:
        k = row["order_id"]
        require(k in ledger)
        seq[k] += 1
        require(int(row["order_item_id"]) == seq[k])
        if seq[k] == 1:
            key = row["seller_id"], row["product_id"]
            price, freight = money(row["price"]), money(row["freight_value"])
            require(all(key) and price > 0)
            unique[k] = key, price, freight
        else:
            unique.pop(k, None)
    paid = Counter()
    seen = set()
    for row in payments:
        k = row["order_id"]
        line = k, row["payment_sequential"]
        require(k in ledger and line not in seen)
        seen.add(line)
        paid[k] += money(row["payment_value"])
    audit = Counter(
        orders=len(ledger), item_rows=sum(seq.values()), payment_rows=len(seen)
    )
    sales = []
    for k, (status, stamp, received) in ledger.items():
        if status != "delivered":
            audit["other_status"] += 1
            continue
        audit["delivered"] += 1
        if k not in unique:
            audit["multiple_or_no_items"] += 1
            continue
        require(k in paid)
        key, price, freight = unique[k]
        sale = Sale(key, datetime.fromisoformat(stamp), price, freight, paid[k])
        sales.append(sale)
        audit["single"] += 1
        audit["missing_delivery_timestamp"] += int(not received)
        audit["payment_lower"] += int(sale.payment < sale.total)
        audit["payment_higher"] += int(sale.payment > sale.total)
        audit["payment_equal"] += int(sale.payment == sale.total)
    return sales, audit


def distribution(sales):
    # Percentiles are order-weighted nearest ranks, in basis points.
    shares = sorted(Fraction(s.freight, s.total) for s in sales)
    return {
        "orders": len(sales),
        "distinct_seller_products": len({s.key for s in sales}),
        "start": str(min(s.at for s in sales).date()),
        "end": str(max(s.at for s in sales).date()),
        "free": sum(s.freight == 0 for s in sales),
        "above_item_price": sum(s.freight > s.price for s in sales),
        "freight_cents": sum(s.freight for s in sales),
        "total_cents": sum(s.total for s in sales),
        "share_basis_points": {
            str(p): round(10000 * shares[(p * len(sales) - 1) // 100])
            for p in (25, 50, 75, 90)
        },
    }


def budgets(sales):
    table = {}
    for amount in BUDGETS:
        cap = amount * 100
        candidates = [s for s in sales if s.price <= cap]
        table[str(amount)] = {
            "price_only": len(candidates),
            "including_freight": sum(s.total <= cap for s in candidates),
            "above_cap": sum(s.total > cap for s in candidates),
            "payment_above_cap": sum(s.payment > cap for s in candidates),
        }
    return table


def same_day(sales):
    """Class ambiguity if only the date, seller, product and item price are known."""
    groups = defaultdict(list)
    for sale in sales:
        groups[sale.key, sale.at.date(), sale.price].append(sale.total)
    groups = {k: totals for k, totals in groups.items() if len(totals) > 1}
    table = {}
    for amount in BUDGETS:
        cap = amount * 100
        stat = Counter(groups=0, mixed=0, orders=0, mixed_orders=0, minimum_errors=0)
        for (_, _, price), totals in groups.items():
            if price > cap:
                continue
            n = len(totals)
            within = sum(t <= cap for t in totals)
            stat["groups"] += 1
            stat["orders"] += n
            if 0 < within < n:
                stat["mixed"] += 1
                stat["mixed_orders"] += n
                stat["minimum_errors"] += min(within, n - within)
        table[str(amount)] = stat
    return {
        "repeated_groups": len(groups),
        "orders": sum(map(len, groups.values())),
        "varied_freight": sum(min(g) != max(g) for g in groups.values()),
        "budgets_brl": table,
    }


def compare(sales):
    """Adjacent distinct purchases, not a time series of quotes for one buyer."""
    groups = defaultdict(list)
    for sale in sales:
        groups[sale.key].append(sale)
    pairs = []
    audit = Counter()
    for group in groups.values():
        times = Counter(s.at for s in group)
        used = False
        for a, b in pairwise(sorted(group, key=lambda s: s.at)):
            audit["adjacent"] += 1
            if times[a.at] != 1 or times[b.at] != 1:
                audit["tied"] += 1
                continue
            if b.at - a.at > timedelta(days=30):
                audit["over_30d"] += 1
                continue
            pairs.append((a, b))
            used = True
        audit["keys_in_pairs"] += int(used)
    audit["pairs"] = len(pairs)
    audit["same_price"] = sum(a.price == b.price for a, b in pairs)
    audit["same_price_other_freight"] = sum(
        a.price == b.price and a.freight != b.freight for a, b in pairs
    )
    cuts = {}
    for pct in CUTS:
        counts = Counter()
        for a, b in pairs:
            sticker_cap = a.price * (100 - pct) // 100
            counts["sticker_drop"] += int(b.price <= sticker_cap)
            counts["sticker_drop_over"] += int(b.price <= sticker_cap < b.total)
            cap = a.total * (100 - pct) // 100
            within = b.total <= cap
            counts["within"] += int(within)
            for method, predicted in (
                ("price", b.price),
                ("prior_freight", b.price + a.freight),
            ):
                counts[method + "_pass"] += int(predicted <= cap)
                counts[method + "_over"] += int(predicted <= cap < b.total)
                counts[method + "_miss"] += int(b.total <= cap < predicted)
            if within:
                counts["same_price_within"] += int(a.price == b.price)
                counts["higher_price_within"] += int(a.price < b.price)
        cuts[str(pct)] = counts
    return {"sample": audit, "cuts_pct": cuts}


def build(path):
    sales, audit = join(
        rows(path, "olist_orders_dataset.csv"),
        rows(path, "olist_order_items_dataset.csv"),
        rows(path, "olist_order_payments_dataset.csv"),
    )
    matched = [s for s in sales if s.total == s.payment]
    return {
        "source": SOURCE,
        "source_license": LICENSE,
        "sha256": SHA,
        "selection": audit,
        "distribution": distribution(sales),
        "budgets_brl": budgets(sales),
        "same_day": same_day(sales),
        "adjacent": compare(sales),
        "payment_matched": {
            "distribution": distribution(matched),
            "budgets_brl": budgets(matched),
        },
    }


def validate(data):
    require(
        data["source"] == SOURCE
        and data["source_license"] == LICENSE
        and data["sha256"] == SHA
    )
    n = data["selection"]
    require(n["orders"] == n["delivered"] + n["other_status"])
    require(n["delivered"] == n["single"] + n["multiple_or_no_items"])
    require(
        n["single"] == n["payment_equal"] + n["payment_lower"] + n["payment_higher"]
    )
    for section, count in (
        (data, n["single"]),
        (data["payment_matched"], n["payment_equal"]),
    ):
        dist = section["distribution"]
        require(
            dist["orders"] == count and 0 < dist["distinct_seller_products"] <= count
        )
        require(0 <= dist["free"] + dist["above_item_price"] <= count)
        require(0 <= dist["freight_cents"] < dist["total_cents"])
        last = 0
        for p in ("25", "50", "75", "90"):
            require(last <= dist["share_basis_points"][p] <= 10000)
            last = dist["share_basis_points"][p]
        old_price = old_total = 0
        for budget in map(str, BUDGETS):
            b = section["budgets_brl"][budget]
            require(old_price <= b["price_only"] <= count)
            require(old_total <= b["including_freight"] <= b["price_only"])
            require(b["price_only"] == b["above_cap"] + b["including_freight"])
            require(0 <= b["payment_above_cap"] <= b["price_only"])
            if section is not data:
                require(b["payment_above_cap"] == b["above_cap"])
            old_price, old_total = b["price_only"], b["including_freight"]
    same = data["same_day"]
    require(
        0 <= same["varied_freight"] <= same["repeated_groups"] <= same["orders"] // 2
    )
    for budget in map(str, BUDGETS):
        s = same["budgets_brl"][budget]
        require(0 <= s["mixed"] <= min(same["varied_freight"], s["groups"]))
        require(s["mixed"] <= s["minimum_errors"] <= s["mixed_orders"] // 2)
        require(
            s["mixed_orders"]
            <= s["orders"]
            <= data["budgets_brl"][budget]["price_only"]
        )
        require(s["groups"] <= min(same["repeated_groups"], s["orders"] // 2))
    pairs = data["adjacent"]["sample"]
    require(
        pairs["adjacent"]
        == n["single"] - data["distribution"]["distinct_seller_products"]
    )
    require(pairs["adjacent"] == pairs["over_30d"] + pairs["tied"] + pairs["pairs"])
    require(
        0 <= pairs["same_price_other_freight"] <= pairs["same_price"] <= pairs["pairs"]
    )
    prior = pairs["pairs"]
    for cut in map(str, CUTS):
        row = data["adjacent"]["cuts_pct"][cut]
        require(
            row["same_price_within"] + row["higher_price_within"]
            <= row["within"]
            <= prior
        )
        require(0 <= row["sticker_drop_over"] <= row["sticker_drop"] <= pairs["pairs"])
        require(row["price_miss"] == 0)
        for method in ("price", "prior_freight"):
            hit = row[method + "_pass"] - row[method + "_over"]
            require(0 <= hit <= row[method + "_pass"] <= pairs["pairs"])
            require(hit + row[method + "_miss"] == row["within"])
        prior = row["within"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--input", type=Path, help="Local Kaggle ZIP or folder of CSV files"
    )
    parser.add_argument("--save", action="store_true", help="Replace saved aggregates")
    args = parser.parse_args()
    if args.save and not args.input:
        parser.error("--save requires --input")
    data = build(args.input) if args.input else json.loads(OUT.read_bytes())
    validate(data)
    if args.save:
        OUT.write_text(
            json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf8"
        )
    elif args.input:
        require(data == json.loads(OUT.read_bytes()))
    print("single-item delivered orders", data["selection"]["single"])
    for amount in map(str, BUDGETS):
        row = data["budgets_brl"][amount]
        print(
            "BRL",
            amount,
            "above cap after freight",
            row["above_cap"],
            "/",
            row["price_only"],
        )


if __name__ == "__main__":
    main()
