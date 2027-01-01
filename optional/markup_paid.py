"""Compare one-check policies over payment-reconciled Olist triples. Aggregates only."""

import argparse
import csv
import json
from collections import Counter, defaultdict
from io import TextIOWrapper
from zipfile import ZipFile

from docs.downloads import offerwatch_rate as tool
from tools.sale_times import unique

from . import zone_history as source

PLAN = source.ROOT / "research/markup-paid-plan.ko.md"
OUT = source.ROOT / "results/markup-paid.json"
PIN = "65b3e1a7cb8b63e6f69b50062b8a47e458960933087245d447e90436cd26d7c6"
PANEL_KEYS = {"state": (), "fixed_price": ("price",), "prefix": ("prefix",)}
POLICIES = (
    "first",
    "registered_gap",
    "reserve",
    "one_read_old",
    "second",
    "last_known",
    "current",
    "retry",
)
CREDIT = source.CREDIT | {
    "url": "https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce",
    "changes": "Reconciled payments with single-line orders and joined item and customer records. Aggregated hypothetical selections from disjoint purchase triples.",
}


def check(condition):
    if not condition:
        raise ValueError("Inconsistent Olist selection replay")


def reconcile(orders, customers, items, payments):
    people, purchases = source.index(customers), source.index(orders)
    grouped = defaultdict(list)
    for key, *item in items:
        check(key in purchases)
        grouped[key].append(item)
    paid, lines = Counter(), Counter()
    seen = set()
    for key, sequence, _, _, raw in payments:
        amount = source.cents(raw)
        check(key in purchases and amount is not None and (key, sequence) not in seen)
        seen.add((key, sequence))
        paid[key] += amount
        lines[key] += 1
    counts = Counter(
        orders=len(purchases),
        payments=len(seen),
        singles=0,
        missing=0,
        mismatch=0,
        matched=0,
        multiple_matched=0,
    )
    result = []
    for key, (who, status, when, _, _, delivery, _) in purchases.items():
        entries = grouped[key]
        if status != "delivered" or len(entries) != 1 or entries[0][0] != "1":
            continue
        row = source.order(when, delivery, entries[0], people[who])
        if row is None:
            continue
        counts["singles"] += 1
        if not lines[key]:
            counts["missing"] += 1
        elif row.price + row.cost != paid[key]:
            counts["mismatch"] += 1
        else:
            counts["matched"] += 1
            counts["multiple_matched"] += int(lines[key] > 1)
            result.append(row)
    return result, counts


def triples(orders, panel):
    groups = defaultdict(lambda: defaultdict(list))
    for r in orders:
        extra = tuple(getattr(r, k) for k in PANEL_KEYS[panel])
        groups[(r.seller, r.product, r.state, *extra)][r.day].append(r)
    for days in groups.values():
        selected = []
        for day, rows in sorted(days.items()):
            if len(rows) != 1 or (selected and day <= selected[-1].delivered):
                continue
            selected.append(rows[0])
            if len(selected) == 3:
                yield tuple(selected)
                selected = []


def scores(group):
    # All amounts use centavos. Exclude the KRW-specific perturbation.
    history = [
        {"unit": r.price, "shipping": r.cost, "total": r.price + r.cost} for r in group
    ]
    limit = history[0]["total"] * 95 // 100
    return {k: tool.score(history, k, limit) for k in POLICIES}


def panel(orders, name):
    counts = Counter(triples=0, eligible=0, constant_price=0, changed_freight=0)
    table = {
        k: Counter(checks=0, hits=0, first_hit=0, gained=0, lost=0) for k in POLICIES
    }
    for triple in triples(orders, name):
        runs = scores(triple)
        counts["triples"] += 1
        counts["constant_price"] += int(len({r.price for r in triple}) == 1)
        counts["changed_freight"] += int(len({r.cost for r in triple}) > 1)
        counts["eligible"] += runs["first"]["eligible"]
        for key, row in runs.items():
            delta = row["hits"] - runs["first"]["hits"]
            table[key].update(
                checks=row["checks"],
                hits=row["hits"],
                first_hit=row["first_hit"],
                gained=int(delta > 0),
                lost=int(delta < 0),
            )
    if counts["triples"] < 30:
        return {"triples": counts["triples"]}
    return {**counts, "policies": table}


def metadata():
    return {
        "credit": CREDIT,
        "archive_sha256": source.ZIP_SHA,
        "plan_sha256": source.digest(PLAN),
        "scope": "Retrospective purchase selection in BRL centavos. No observed watches or alert outcomes.",
        "limit_percent": 95,
    }


def records(path=source.SOURCE):
    check(source.digest(path) == source.ZIP_SHA)
    with (
        ZipFile(path) as arc,
        arc.open("olist_order_payments_dataset.csv") as raw,
        TextIOWrapper(raw, encoding="utf-8", newline="") as text,
    ):
        payments = csv.reader(text, strict=True)
        check(
            next(payments)
            == [
                "order_id",
                "payment_sequential",
                "payment_type",
                "payment_installments",
                "payment_value",
            ]
        )
        return reconcile(*(source.read(arc, k) for k in source.HEADERS), payments)


def rebuild(path=source.SOURCE):
    rows, counts = records(path)
    return {
        **metadata(),
        "filter": counts,
        "panels": {name: panel(rows, name) for name in PANEL_KEYS},
    }


def audit_panel(data):
    n = data["triples"]
    if n < 30:
        check(set(data) == {"triples"})
        return
    eligible = data["eligible"]
    check(0 <= eligible <= n)
    for name in ("changed_freight", "constant_price"):
        check(0 <= data[name] <= n)
    policies = data["policies"]
    check(set(policies) == set(POLICIES))
    first = policies["first"]
    for name, row in policies.items():
        check(set(row) == {"checks", "hits", "first_hit", "gained", "lost"})
        check(all(type(v) is int and v >= 0 for v in row.values()))
        check(row["first_hit"] <= row["hits"] <= eligible)
        check(row["hits"] <= row["checks"] <= n * (2 if name == "retry" else 1))
        check(first["hits"] + row["gained"] - row["lost"] == row["hits"])
        check(
            row["gained"] <= eligible - first["hits"] and row["lost"] <= first["hits"]
        )
    check(first["gained"] == first["lost"] == 0)
    check(first["hits"] == first["first_hit"])
    reserve = policies["reserve"]
    registered = policies["registered_gap"]
    check(registered["checks"] <= reserve["checks"] <= first["checks"])
    check(registered["hits"] <= reserve["hits"])
    check(policies["second"] == policies["last_known"])
    for name in ("current", "retry"):
        check(policies[name]["first_hit"] == eligible)
    check(policies["current"]["checks"] == eligible)
    check(policies["retry"]["checks"] >= first["checks"])


def audit(data):
    for k, v in metadata().items():
        check(data[k] == v)
    counts = data["filter"]
    check(counts["singles"] == 86835)
    check(
        counts["matched"] + counts["missing"] + counts["mismatch"] == counts["singles"]
    )
    check(0 <= counts["multiple_matched"] <= counts["matched"])
    panels = data["panels"]
    check(set(panels) == set(PANEL_KEYS))
    for row in panels.values():
        check(0 <= row["triples"] * 3 <= counts["matched"])
        audit_panel(row)
    fixed = panels["fixed_price"]
    check(fixed["constant_price"] == fixed["triples"])
    check(fixed["policies"]["registered_gap"]["checks"] == 0)
    check(fixed["policies"]["reserve"] == fixed["policies"]["second"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--raw",
        action="store_true",
        help="Recompute the complete comparison from the pinned local Olist archive.",
    )
    args = parser.parse_args()
    check(source.digest(OUT) == PIN)
    doc = json.loads(OUT.read_bytes(), object_pairs_hook=unique)
    audit(doc)
    if args.raw:
        check(rebuild() == doc)
    print(
        "Olist payment-reconciled purchase triples",
        doc["panels"]["state"]["triples"],
        "recomputed" if args.raw else "aggregate checked",
    )


if __name__ == "__main__":
    main()
