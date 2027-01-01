"""Reconcile shipping evidence in UCI invoices and two separate WooCommerce labs.

No order, customer, item, time or amount leaves the aggregation functions.
The default command checks public aggregates and both local lab captures.
"""

import argparse
import hashlib
import json
import re
from collections import Counter, defaultdict
from decimal import Decimal
from itertools import pairwise, product
from typing import NamedTuple

from tools.sale_times import require, unique

from . import bounds_store, retail
from .evening_retail import uk_rows
from .woo import basket_drift

OUT = retail.ROOT / "results/fare-history.json"
PLAN = retail.ROOT / "research/fare-history-plan.ko.md"
PLAN_SHA = "96a173762858ae01b42ed5a88ea6e351fdafa5170275e748d9739db39da834bf"
PIN = "237ceadd2853730bf1c4aa106b53aa810bdf3c2799a25aa7ad925432af96f32b"
BASKET = "386e3cdfacbc92c2e63a0d90ad073d9771ab1e4dcfcfa373d93e740bb72cc147"
CREDIT = {
    "source": "Daqing Chen (2015), Online Retail, UCI Machine Learning Repository",
    "url": "https://doi.org/10.24432/C5BW33",
    "license": "https://creativecommons.org/licenses/by/4.0/",
    "changes": "Filtered complete invoices and aggregated postage contrasts under 16 matching rules.",
}
FLAGS = ("basket", "quantity", "country", "buyer")
CONTEXTS = list(product((False, True), repeat=4))
CAUSES = ("invalid", "mixed", "other", "postageCount", "noProducts", "retained")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Bill(NamedTuple):
    day: int
    country: str
    buyer: str | None
    products: tuple
    quantity: int
    unit: Decimal


def invoices(rows):
    """Exclude the entire invoice if it contains even one inadmissible row."""
    by_invoice = defaultdict(list)
    count = 0
    for row in rows:
        count += 1
        by_invoice[row["A"]].append(
            (
                row.get("B", ""),
                row.get("C") == "POSTAGE",
                int(row["D"]),
                Decimal(row["F"]),
                Decimal(row["E"]),
                row.get("G"),
                row.get("H"),
            )
        )
    stats = Counter(dict.fromkeys(CAUSES, 0))
    kept = []
    for invoice, lines in by_invoice.items():
        if invoice.upper().startswith("C") or any(
            n <= 0 or p <= 0 for _, _, n, p, *_ in lines
        ):
            stats["invalid"] += 1
            continue
        when, buyer, country = lines[0][4:]
        if not country or any(line[4:] != lines[0][4:] for line in lines):
            stats["mixed"] += 1
            continue
        goods = []
        fees = []
        for sku, postage, n, p, *_ in lines:
            if sku == "POST" and postage:
                fees.append((n, p))
            elif re.fullmatch("[0-9]{5}[A-Za-z]*", sku):
                goods.append((sku, n, p))
            else:
                break
        if len(goods) + len(fees) != len(lines):
            stats["other"] += 1
        elif len(fees) != 1:
            stats["postageCount"] += 1
        elif not goods:
            stats["noProducts"] += 1
        else:
            kept.append(Bill(int(when), country, buyer, tuple(sorted(goods)), *fees[0]))
            stats["retained"] += 1
    return kept, {"lines": count, "invoices": len(by_invoice), "outcomes": dict(stats)}


def contrasts(group):
    """One flag per repeated group, regardless of its number of invoice pairs."""
    same = defaultdict(list)
    for row in group:
        same[row.quantity].append(row)

    # If both day and cost vary, at least one cross-day pair has distinct costs.
    def change(rows):
        return len({r.unit for r in rows}) > 1

    def dates(rows):
        return len({r.day for r in rows}) > 1

    different = len({r.quantity * r.unit for r in group}) > 1
    return {
        "total": different,
        "totalAcrossDays": different and dates(group),
        "unit": change(group),
        "comparable": any(len(g) > 1 for g in same.values()),
        "comparableAcrossDays": any(dates(g) for g in same.values()),
        "samePostageQuantity": any(change(g) for g in same.values()),
        "sameQuantityAcrossDays": any(change(g) and dates(g) for g in same.values()),
    }


def compare(bills, flags):
    basket, quantity, country, buyer = flags
    groups = defaultdict(list)
    used = 0
    for bill in bills:
        if buyer and not bill.buyer:
            continue
        used += 1
        terms = tuple(
            sorted((s, q if quantity else None, p) for s, q, p in bill.products)
        )
        # A whole basket retains duplicate rows. Per-item grouping deduplicates
        # only within the current invoice, so one row cannot pair with itself.
        keys = [terms] if basket else set(terms)
        for key in keys:
            groups[
                key, bill.country if country else None, bill.buyer if buyer else None
            ].append(bill)
    stats = Counter(dict.fromkeys(contrasts([]), 0))
    repeated = 0
    for group in groups.values():
        if len(group) > 1:
            repeated += 1
            stats.update(contrasts(group))
    return {
        "match": dict(zip(FLAGS, flags, strict=True)),
        "used": used,
        "memberships": sum(map(len, groups.values())),
        "groups": len(groups),
        "repeat": repeated,
        **stats,
    }


def uk(rows):
    bills, stats = invoices(rows)
    single = [b for b in bills if len(b.products) == 1]
    return {
        **stats,
        "missingBuyer": sum(not b.buyer for b in bills),
        "oneRow": len(single),
        "oneItem": sum(b.products[0][1] == 1 for b in single),
        "panels": [compare(bills, c) for c in CONTEXTS],
    }


def verified(path, pin):
    require(digest(path) == pin)
    return json.loads(path.read_bytes(), object_pairs_hook=unique)


def shipping(price, terms):
    return terms["fee"] if price < terms["minimum"] else 0


def same_public(data):
    for observations in data["scenes"].values():
        for before, after in pairwise(observations):
            for old, new in zip(before["products"], after["products"], strict=True):
                sku = new["sku"]
                if (
                    not new["is_in_stock"]
                    or new != old
                    or before["html"][sku] != after["html"][sku]
                ):
                    continue
                unit = int(new["prices"]["price"])
                prior = unit + shipping(unit, before["terms"])
                published = unit + shipping(unit, after["terms"])
                receipt = after["carts"][sku]
                require(
                    receipt["status"] == "ready"
                    and receipt["total"] - receipt["shipping"] == unit
                )
                yield unit, prior, published, receipt["total"]


def replay(rows, unit_limit, ceiling):
    """Replay independent pairs, not consecutive deliveries to a single watch."""
    methods = (
        "previousOnly",
        "previousExact",
        "previousCart",
        "previousCorrection",
        "currentExact",
        "unitCart",
    )
    output = {
        name: {"carts": 0, "correct": 0, "wrong": 0, "missed": 0} for name in methods
    }
    changes = Counter(
        dict.fromkeys(
            [
                "wasEligible",
                "eligible",
                "gained",
                "lost",
                "stillEligibleChanged",
                "changed",
            ],
            0,
        )
    )
    for unit, prior, new, cart in rows:
        wanted = unit <= unit_limit
        was = wanted and prior <= ceiling
        now = wanted and cart <= ceiling
        published = wanted and new <= ceiling
        changes.update(
            {
                "wasEligible": was,
                "eligible": now,
                "gained": not was and now,
                "lost": was and not now,
                "stillEligibleChanged": was and now and prior != cart,
                "changed": prior != cart,
            }
        )
        # A correction arriving after selection cannot undo a skipped read.
        for name, read, propose, amount in [
            ("previousOnly", False, was, prior),
            ("previousExact", was, was and now and prior == cart, cart),
            ("previousCart", was, was and now, cart),
            ("previousCorrection", was, was and now and new == cart, cart),
            (
                "currentExact",
                published,
                published and now and new == cart,
                cart,
            ),
            ("unitCart", wanted, now, cart),
        ]:
            result = output[name]
            result["carts"] += int(read)
            good = propose and amount == cart and now
            result["correct"] += int(good)
            result["wrong"] += int(propose and not good)
            result["missed"] += int(now and not good)
    return {"pairs": len(rows), **changes, "policies": output}


def lab_panels():
    source = verified(bounds_store.OUT, bounds_store.PIN)
    bounds_store.verify(source)
    same = list(same_public(source))
    return {"bounds": replay(same, 97000, 100000), "fold": replay(same, 98000, 101000)}


def carts():
    data = verified(basket_drift.REPORT, BASKET)
    basket_drift.verify(data)
    counts = Counter()
    for row in data["rows"]:
        fresh = row["fresh"]["quote"]
        for sample in row["sessions"].values():
            counts["read"] += 1
            v = sample["view"]
            if not 0 < v["total"] <= 100000:
                continue
            counts["amount"] += 1
            match = fresh["status"] == "ready" and v["total"] == fresh["total"]
            counts["amountDiffers"] += int(not match)
            if v["units"] != 1 or v["option"] != "queen":
                continue
            counts["item"] += 1
            if v["destination"] != "home":
                counts["sameAmountWrongDestination"] += int(match)
                continue
            counts["destination"] += 1
            if basket_drift.classify(v) == "candidate":
                require(match)
                counts["bound"] += 1
    return dict(counts)


def envelope(orders):
    return {
        "plan": digest(PLAN),
        "credit": CREDIT,
        "sources": {
            "retail": retail.SHA256,
            "bounds": bounds_store.PIN,
            "drift": BASKET,
        },
        "invoices": orders,
        "pairs": lab_panels(),
        "existingCart": carts(),
    }


def check(data):
    require(data["plan"] == PLAN_SHA)
    orders = data["invoices"]
    # JSON separates booleans from integers even when Python compares them equal.
    require(
        json.dumps(data, sort_keys=True) == json.dumps(envelope(orders), sort_keys=True)
    )
    stats = orders["outcomes"]
    require(
        set(orders)
        == {
            "lines",
            "invoices",
            "outcomes",
            "missingBuyer",
            "oneRow",
            "oneItem",
            "panels",
        }
    )
    require(all(type(n) is int and n >= 0 for n in stats.values()))
    require(
        all(
            type(orders[k]) is int and orders[k] >= 0
            for k in ("lines", "invoices", "missingBuyer", "oneRow", "oneItem")
        )
    )
    require(orders["missingBuyer"] <= stats["retained"])
    require(
        set(stats) == set(CAUSES) and sum(stats.values()) == orders["invoices"] == 25900
    )
    require(orders["lines"] == 541909)
    require(0 <= orders["oneItem"] <= orders["oneRow"] <= stats["retained"])
    panels = {}
    for flags, panel in zip(CONTEXTS, orders["panels"], strict=True):
        require(
            set(panel)
            == {"match", "used", "memberships", "repeat", "groups", *contrasts([])}
        )
        require(panel["match"] == dict(zip(FLAGS, flags, strict=True)))
        require(all(type(flag) is bool for flag in panel["match"].values()))
        require(
            all(type(n) is int and n >= 0 for k, n in panel.items() if k != "match")
        )
        require(panel["used"] == stats["retained"] - flags[3] * orders["missingBuyer"])
        require(
            panel["repeat"] <= panel["groups"] <= panel["memberships"] - panel["repeat"]
        )
        require(panel["memberships"] >= panel["used"])
        if flags[0]:
            require(panel["memberships"] == panel["used"])
        require(
            panel["sameQuantityAcrossDays"]
            <= panel["samePostageQuantity"]
            <= panel["unit"]
            <= panel["repeat"]
        )
        require(
            panel["sameQuantityAcrossDays"]
            <= panel["totalAcrossDays"]
            <= panel["total"]
            <= panel["repeat"]
        )
        require(
            panel["sameQuantityAcrossDays"]
            <= panel["comparableAcrossDays"]
            <= panel["comparable"]
            <= panel["repeat"]
        )
        require(panel["samePostageQuantity"] <= panel["comparable"])
        require(panel["samePostageQuantity"] <= panel["total"])
        for idx in (1, 2):
            if flags[idx]:
                weaker = flags[:idx] + (False,) + flags[idx + 1 :]
                require(panels[weaker]["groups"] <= panel["groups"])
        panels[flags] = panel


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--crosscheck",
        action="store_true",
        help="Also recompute the UCI panels from artifacts/online-retail.zip.",
    )
    args = parser.parse_args()
    document = verified(OUT, PIN)
    check(document)
    if args.crosscheck:
        require(document["invoices"] == uk(uk_rows()))
        print("Recomputed all 16 invoice panels from the original UCI archive.")
    else:
        print("Checked 16 saved invoice panels without the original UCI archive.")
    print("Replayed both WooCommerce controls.")


if __name__ == "__main__":
    main()
