"""Aggregate disjoint same-seller/category/destination freight comparisons, offline only."""

import argparse
import csv
import hashlib
import io
import json
from bisect import bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from fractions import Fraction
from itertools import combinations, permutations
from pathlib import Path
from statistics import median_low
from zipfile import ZipFile, is_zipfile

from . import parcel_history as base

OUT = base.OUT.with_name("parcel-history-rank.json")
FROZEN = "303658ccb629ff0a04943f2fe03ec5ff05935c5f6f1a2a8fe07e1ed6449b6286"
EXTRA = {
    "olist_customers_dataset.csv": "983a422239e1712ded753b3bf9ecf47dc73f144d306029dcfa99e70a226883d2",
    "olist_products_dataset.csv": "3e6569628a17fbc75fd206ee357b59e20364b9afa90f5b6cd5b4d624c58aa9cc",
    "olist_sellers_dataset.csv": "1f643d2b950373b85735e7794b20986f528d7a000432e7c6f9bcbb44d0846a0e",
}
START = date(2018, 1, 1)
END = date(2018, 9, 1)
CHECK = base.require


def details(root, name):
    src = root / name if root.is_dir() else root
    if not src.is_file():
        src = root / (name + ".zip")
    if is_zipfile(src):
        with ZipFile(src) as z:
            CHECK(
                z.namelist().count(name) == 1
                and z.getinfo(name).file_size <= 20_000_000
            )
            raw = z.read(name)
    else:
        CHECK(src.stat().st_size <= 20_000_000)
        raw = src.read_bytes()
    CHECK(hashlib.sha256(raw).hexdigest() == EXTRA[name])
    yield from csv.DictReader(
        io.TextIOWrapper(io.BytesIO(raw), encoding="utf8", newline="")
    )


@dataclass(frozen=True)
class Item:
    at: datetime
    received: date
    shop: str
    origin: str
    destination: str
    city: str
    category: str
    sku: str
    grams: int
    price: int
    fee: int

    @property
    def total(self):
        return self.price + self.fee


def load(root, other):
    def table(label):
        return details(other, "olist_" + label + "_dataset.csv")

    regions = {
        r["customer_id"]: (r["customer_state"], r["customer_city"])
        for r in table("customers")
    }
    items = {
        r["product_id"]: (r["product_category_name"], int(r["product_weight_g"] or 0))
        for r in table("products")
    }
    merchants = {r["seller_id"]: r["seller_state"] for r in table("sellers")}
    orders = {}
    for row in base.rows(root, "olist_orders_dataset.csv"):
        if row["order_status"] == "delivered":
            orders[row["order_id"]] = (
                datetime.fromisoformat(row["order_purchase_timestamp"]),
                row["order_delivered_customer_date"],
                regions[row["customer_id"]],
            )
    products = {}
    for row in base.rows(root, "olist_order_items_dataset.csv"):
        k = row["order_id"]
        products[k] = (
            None
            if k in products
            else (
                row["seller_id"],
                row["product_id"],
                base.money(row["price"]),
                base.money(row["freight_value"]),
            )
        )
    paid = Counter()
    for row in base.rows(root, "olist_order_payments_dataset.csv"):
        paid[row["order_id"]] += base.money(row["payment_value"])
    audit = Counter(
        customers=len(regions),
        sellers=len(merchants),
        products=len(items),
        delivered=len(orders),
    )
    output = []
    for k, (at, when, (state, city)) in orders.items():
        if not products.get(k):
            continue
        audit["single"] += 1
        shop, sku, price, fee = products[k]
        cat, grams = items[sku]
        if paid[k] != price + fee:
            audit["other_payment"] += 1
        elif not when or datetime.fromisoformat(when) < at:
            audit["invalid_receipt"] += 1
        elif not (cat and state and city and merchants[shop]):
            audit["missing_group"] += 1
        else:
            output.append(
                Item(
                    at,
                    date.fromisoformat(when[:10]),
                    shop,
                    merchants[shop],
                    state,
                    city,
                    cat,
                    sku,
                    grams,
                    price,
                    fee,
                )
            )
    audit["retained"] = len(output)
    audit["assessment"] = sum(START <= s.at.date() < END for s in output)
    return output, audit


def period(s, monthly):
    p = s.at.date()
    return p.replace(day=1, month=p.month if monthly else (p.month - 1) // 3 * 3 + 1)


def bundles(items, *, monthly=False, city=False, width=25, size=3):
    CHECK(type(size) is int and size in (2, 3) and type(width) is int and width >= 0)
    groups = defaultdict(dict)
    out = []
    for row in sorted(items, key=lambda s: s.at):
        if START <= row.at.date() < END:
            key = (
                period(row, monthly),
                row.shop,
                row.category,
                row.destination,
                row.city if city else "",
            )
            groups[key].setdefault(row.sku, row)
    for (when, *_), catalog in groups.items():
        rows = sorted(catalog.values(), key=lambda s: (s.price, s.at, s.sku))
        i = 0
        while i + size <= len(rows):
            if rows[i + size - 1].price * 100 <= rows[i].price * (100 + width):
                out.append((when, tuple(rows[i : i + size])))
                i += size
            else:
                i += 1
    return out, {
        "groups": len(groups),
        "first_sku": sum(map(len, groups.values())),
        "triples_or_pairs": len(out),
    }


def keys(s):
    return (
        ("sku", s.shop, s.sku, s.destination),
        ("city", s.shop, s.destination, s.city),
        ("area", s.shop, s.destination),
        ("seller", s.shop),
        ("route", s.origin, s.destination),
        ("dest", s.destination),
        ("all",),
    )


@dataclass(frozen=True)
class Forecast:
    seller: Fraction
    area: Fraction
    last: int
    nearest: int
    distribution: tuple
    support: str


def history(items, when):
    recent = defaultdict(list)
    for x in items:
        if x.at.date() < when and x.received < when:
            for k in keys(x):
                recent[k].append(x)
    return recent


def forecast(history, s):
    sku, city, area, seller, route, dest, global_ = keys(s)
    CHECK(history.get(global_))

    def mean(*candidates):
        values = next(history[k] for k in candidates if history.get(k))
        return Fraction(sum(x.fee for x in values), len(values))

    pool = next(
        k
        for k in (sku, city, area, route, dest, global_)
        if len(history.get(k, ())) >= (3 if k == city else 1)
    )

    def distance(x):
        gap = abs(s.grams - x.grams) if s.grams and x.grams else 10000000
        return gap, -x.received.toordinal(), -x.at.toordinal()

    close = sorted(history[pool], key=distance)[:9]
    fees = tuple(sorted(x.fee for x in close))
    local = median_low(fees)
    last = max(history[sku], key=lambda x: x.at).fee if history.get(sku) else local
    return Forecast(
        mean(seller, global_), mean(area, seller, global_), last, local, fees, pool[0]
    )


FORMATS = {
    "quarter": {},
    "city": {"city": True},
    "month": {"monthly": True},
    "tight": {"width": 10},
    "wide": {"width": 50},
    "pairs": {"size": 2},
}
METHODS = (
    "price",
    "cheapest",
    "seller",
    "area",
    "last",
    "nearest",
    "fallback",
    "chance",
    "two",
    "all",
    "low",
    "high",
    "exact",
)
DETAILS = (
    "price",
    "cheapest",
    "area",
    "nearest",
    "fallback",
    "chance",
    "two",
    "all",
    "exact",
)
FIELDS = ("best", "lower", "missed", "carts", "failed", "http")
CAPS = ("plus20", "plus10", "plus30", "brl100")


def limits(prices):
    return dict(
        zip(
            CAPS,
            (
                min(prices) * 120 // 100,
                min(prices) * 110 // 100,
                min(prices) * 130 // 100,
                10000,
            ),
            strict=True,
        )
    )


def filters(group, models, cap):
    prices = [r.price for r in group]

    def acceptable(fees):
        return [i for i, fee in enumerate(fees) if prices[i] + fee <= cap]

    ok = acceptable([0] * len(group))
    choices = {
        "price": ok,
        "cheapest": ok,
        "two": ok,
        "all": ok,
        "exact": acceptable(x.fee for x in group),
        "low": acceptable(max(0, x.fee - 200) for x in group),
        "high": acceptable(x.fee + 200 for x in group),
    }
    for k in ("seller", "area", "last", "nearest"):
        choices[k] = acceptable(getattr(m, k) for m in models)
    choices["fallback"] = choices["nearest"] or ok
    q = {}
    for i in ok:
        z = models[i].distribution
        q[i] = Fraction(1 + bisect_right(z, cap - prices[i]), len(z) + 2)
    choices["chance"] = ok
    return choices, q


def choose(method, order, group, models, inputs):
    choices, q = inputs
    options = [i for i in order if i in choices[method]]
    if not options:
        return []
    if method == "cheapest":
        return [min(options, key=lambda i: group[i].price)]
    if method == "chance":
        mass = {}
        reach = 1
        for i in options:
            mass[i] = reach * q[i]
            reach *= 1 - q[i]
        return [max(options, key=mass.__getitem__)]
    if method == "fallback" and not choices["nearest"]:
        return [min(options, key=lambda i: group[i].price + models[i].nearest)]
    return options if method == "all" else options[: 2 if method == "two" else 1]


def evaluate(options, qualified, gold):
    # Synthetic HTTP equivalents use the earlier Bouquet one-cart convention.
    for j, i in enumerate(options, 1):
        if i in qualified:
            return (int(i == gold), int(i != gold), 0, j, j - 1, 1 + 3 * (j - 1) + 4)
    n = len(options)
    return (0, 0, int(gold is not None), n, n, 1 + 3 * n)


def empty(methods):
    return {
        "bundles": 0,
        "trials": 0,
        "eligible": 0,
        "mixed": 0,
        "methods": {m: [0] * len(FIELDS) for m in methods},
    }


def count(report, order, group, models, inputs):
    choices, _ = inputs
    gold = next((i for i in order if i in choices["exact"]), None)
    report["trials"] += 1
    report["eligible"] += gold is not None
    gains = {}
    for name, counters in report["methods"].items():
        options = choose(name, order, group, models, inputs)
        metric = evaluate(options, choices["exact"], gold)
        for i, v in enumerate(metric):
            counters[i] += v
        gains[name] = metric[0]
    return gains


def analyze(rows, detail):
    methods = METHODS if detail else DETAILS
    caps = CAPS if detail else CAPS[:1]
    tables = {k: empty(methods) for k in caps}
    cheap = empty(DETAILS)
    by_fit = {"none": empty(DETAILS), "possible": empty(DETAILS)}
    periods = {}
    data = Counter()
    supports = Counter()
    sellers = Counter()
    seller_lost = Counter()
    for when, group, models in rows:
        n = len(group)
        shop = group[0].shop
        sellers[shop] += 1
        supports.update(x.support for x in models)
        quarter = str(when)
        q = periods.setdefault(quarter, empty(DETAILS))
        data["rows"] += n
        data["identical_city"] += len({x.city for x in group}) == 1
        span = (max(x.at for x in group) - min(x.at for x in group)).days
        data["within_7_days"] += span < 7
        data["within_30_days"] += span < 30
        data["total_distinct"] += len({r.total for r in group}) > 1
        data["strictly_better_other"] += min(r.total for r in group) < min(
            r.total for r in group if r.price == group[0].price
        )
        reversed_any = False
        for x, y in combinations(group, 2):
            CHECK(x.price <= y.price and x.sku != y.sku)
            if x.price < y.price:
                data["strict_pairs"] += 1
                data["reversals"] += int(x.total > y.total)
                reversed_any |= x.total > y.total
            else:
                data["tie_pairs"] += 1
                data["tie_different_total"] += x.total != y.total
        data["reversed_any"] += reversed_any
        prices = [x.price for x in group]
        for name, table in tables.items():
            cap = limits(prices)[name]
            setup = filters(group, models, cap)
            choices, _ = setup
            mix = 0 < len(choices["exact"]) < len(choices["price"])
            table["bundles"] += 1
            table["mixed"] += mix
            if name == CAPS[0]:
                share = by_fit["possible" if choices["exact"] else "none"]
                data["all_three_would_fail"] += (
                    not choices["exact"] and len(choices["price"]) == 3
                )
                for t in (q, cheap, share):
                    t["bundles"] += 1
                    t["mixed"] += mix
                count(cheap, tuple(range(n)), group, models, setup)
                for x in group:
                    if x.price <= cap:
                        data["price_available"] += 1
                        data["above"] += x.total > cap
                        data["above_within_2"] += cap < x.total <= cap + 200
                        data["below_within_2"] += cap - 200 <= x.total <= cap
            for order in permutations(range(n)):
                hit = count(table, order, group, models, setup)
                if name == CAPS[0]:
                    count(q, order, group, models, setup)
                    if detail:
                        count(share, order, group, models, setup)
                    seller_lost[shop] += hit["exact"] - hit["nearest"]
    data["sellers"] = len(sellers)
    data["largest_seller"] = max(sellers.values(), default=0)
    data["sellers_with_loss"] = sum(v > 0 for v in seller_lost.values())
    data["largest_seller_loss"] = max(seller_lost.values(), default=0)
    data["largest_seller_impact"] = (
        seller_lost[max(sellers, key=sellers.get)] if sellers else 0
    )
    out = {"summary": data, "support": supports, "cap": tables}
    if detail:
        out.update(price_order=cheap, periods=periods, by_fit=by_fit)
    return out


def repeat_key(x):
    return period(x, False), x.shop, x.sku, x.destination, x.price


def transfer(rows, panel):
    """Post hoc, selective control. Prior purchases precede *all* new purchases."""
    index = defaultdict(list)
    for x in sorted(rows, key=lambda r: r.at):
        if START <= x.at.date() < END:
            index[repeat_key(x)].append(x)
    availability = Counter(dict.fromkeys(("0", "1", "2", "3"), 0))
    metrics = Counter()
    shops = set()
    outcome = empty((*DETAILS, "carry"))
    for _, group, models in panel:
        when = max(x.at for x in group)
        subsequent = [
            next((r for r in index[repeat_key(x)] if r.at > when), None) for x in group
        ]
        availability[str(sum(x is not None for x in subsequent))] += 1
        if None in subsequent:
            continue
        shops.add(group[0].shop)
        cap = limits([x.price for x in group])["plus20"]
        for x, y in zip(group, subsequent, strict=True):
            metrics["fee_changed"] += x.fee != y.fee
            metrics["city_changed"] += x.city != y.city
            metrics["inside_to_out"] += x.total <= cap < y.total
            metrics["out_to_inside"] += y.total <= cap < x.total
        choices, probs = filters(subsequent, models, cap)
        choices["carry"] = [i for i, x in enumerate(group) if x.total <= cap]
        outcome["bundles"] += 1
        outcome["mixed"] += 0 < len(choices["exact"]) < len(choices["price"])
        for order in permutations(range(3)):
            count(outcome, order, subsequent, models, (choices, probs))
    return {
        "coverage": availability,
        "differences": metrics,
        "sellers": len(shops),
        "table": outcome,
    }


def compute(root, other):
    rows, audit = load(root, other)
    sources = {**base.SHA, **EXTRA}
    pending = defaultdict(list)
    panels = {}
    for name, config in FORMATS.items():
        groups, counts = bundles(rows, **config)
        panels[name] = {"filter": counts}
        for when, group in groups:
            pending[when].append((name, group))
    inputs = defaultdict(list)
    for when, groups in sorted(pending.items()):
        refs = history(rows, when)
        cache = {}
        for name, group in groups:
            for x in group:
                if x not in cache:
                    cache[x] = forecast(refs, x)
            inputs[name].append((when, group, tuple(cache[x] for x in group)))
        del refs
    for name, result in panels.items():
        result.update(analyze(inputs[name], name == "quarter"))
    return {
        "sha256": sources,
        "audit": audit,
        "columns": list(FIELDS),
        "panels": panels,
        "transfer": transfer(rows, inputs["quarter"]),
    }


def verify_table(t, size, methods, orders):
    CHECK(set(t) == {"bundles", "trials", "eligible", "mixed", "methods"})
    CHECK(t["trials"] == orders * t["bundles"] and t["eligible"] % orders == 0)
    CHECK(0 <= orders * t["mixed"] <= t["eligible"] <= t["trials"])
    lines = t["methods"]
    CHECK(set(lines) == set(methods))
    for k, counts in lines.items():
        CHECK(all(type(v) is int and v >= 0 for v in counts))
        best, lower, missed, carts, failed, http = counts
        CHECK(best + lower + missed == t["eligible"])
        CHECK(carts == best + lower + failed)
        CHECK(http == t["trials"] + 3 * failed + 4 * (best + lower))
        limit = size if k == "all" else 2 if k == "two" else 1
        CHECK(carts <= limit * t["trials"])
        if k in ("price", "two", "all", "exact", "low"):
            CHECK(lower == 0)
        if k in ("exact", "high"):
            CHECK(failed == 0)
    CHECK(lines["all"][0] == lines["exact"][0] == t["eligible"])
    CHECK(lines["price"][0] <= lines["two"][0] <= t["eligible"])
    CHECK(lines["price"][3] <= lines["two"][3] <= lines["all"][3])
    CHECK(lines["fallback"][0] >= lines["nearest"][0])
    CHECK(lines["price"][3] == lines["fallback"][3] == lines["chance"][3])
    if size == 2:
        CHECK(lines["two"] == lines["all"])


def verify(report):
    CHECK(set(report) == {"audit", "panels", "sha256", "transfer", "columns"})
    CHECK(
        report["columns"] == list(FIELDS) and report["sha256"] == {**base.SHA, **EXTRA}
    )
    audit = report["audit"]
    CHECK(audit["single"] == 86843 and audit["delivered"] == 96478)
    CHECK(
        audit["retained"]
        + audit["other_payment"]
        + audit["invalid_receipt"]
        + audit["missing_group"]
        == audit["single"]
    )
    CHECK(0 < audit["assessment"] <= audit["retained"])
    CHECK(report["panels"].keys() == FORMATS.keys())
    for name, panel in report["panels"].items():
        size = FORMATS[name].get("size", 3)
        n = panel["filter"]["triples_or_pairs"]
        m = panel["summary"]
        CHECK(n * size == m["rows"] == sum(panel["support"].values()))
        CHECK(m["rows"] <= panel["filter"]["first_sku"] <= audit["assessment"])
        CHECK(m["strict_pairs"] + m["tie_pairs"] == n * (size * (size - 1) // 2))
        CHECK(0 <= m["reversed_any"] <= m["reversals"] <= m["strict_pairs"])
        CHECK(
            0 <= m["above_within_2"] <= m["above"] <= m["price_available"] <= m["rows"]
        )
        CHECK(0 <= m["below_within_2"] <= m["price_available"] - m["above"])
        CHECK(0 <= m["within_7_days"] <= m["within_30_days"] <= n)
        CHECK(0 <= m["sellers_with_loss"] <= m["sellers"] <= n)
        CHECK(set(panel["cap"]) == set(CAPS if name == "quarter" else CAPS[:1]))
        for t in panel["cap"].values():
            CHECK(t["bundles"] == n)
            verify_table(
                t,
                size,
                METHODS if name == "quarter" else DETAILS,
                6 if size == 3 else 2,
            )
    main = report["panels"]["quarter"]
    core = main["cap"]["plus20"]
    CHECK(
        main["cap"]["plus10"]["eligible"]
        <= core["eligible"]
        <= main["cap"]["plus30"]["eligible"]
    )
    verify_table(main["price_order"], 3, DETAILS, 1)
    CHECK(main["price_order"]["eligible"] * 6 == core["eligible"])
    for mapping in ("periods", "by_fit"):
        subs = main[mapping]
        for segment in subs.values():
            verify_table(segment, 3, DETAILS, 6)
        for k in ("bundles", "eligible", "trials", "mixed"):
            CHECK(sum(p[k] for p in subs.values()) == core[k])
        for method in DETAILS:
            for i, v in enumerate(core["methods"][method]):
                CHECK(sum(p["methods"][method][i] for p in subs.values()) == v)
    CHECK(main["by_fit"]["none"]["eligible"] == 0)
    CHECK(main["by_fit"]["possible"]["trials"] == core["eligible"])
    carried = report["transfer"]
    CHECK(sum(carried["coverage"].values()) == core["bundles"])
    verify_table(carried["table"], 3, (*DETAILS, "carry"), 6)
    CHECK(carried["table"]["bundles"] == carried["coverage"]["3"])
    diff = carried["differences"]
    CHECK(
        diff["inside_to_out"] + diff["out_to_inside"]
        <= diff["fee_changed"]
        <= 3 * carried["coverage"]["3"]
    )


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument(
        "--input", type=Path, help="official Olist archive or folder of CSVs"
    )
    cli.add_argument(
        "--details",
        type=Path,
        help="optional separate source for customer, seller, product files",
    )
    args = cli.parse_args()
    CHECK(args.input or not args.details)
    raw = OUT.read_bytes()
    CHECK(hashlib.sha256(raw).hexdigest() == FROZEN)
    report = json.loads(raw)
    verify(report)
    if args.input:
        CHECK(compute(args.input, args.details or args.input) == report)
    print(json.dumps(report["panels"]["quarter"]["cap"]["plus20"], indent=2))


if __name__ == "__main__":
    main()
