"""Compare remembered freight only after the source order was delivered.

This optional, non-commercial Olist study publishes aggregate counts and errors.
The default command works from the aggregate file with no source archive.
"""

import argparse
import csv
import json
import re
from collections import Counter, defaultdict
from datetime import datetime
from hashlib import sha256
from io import TextIOWrapper
from itertools import combinations
from pathlib import Path
from typing import NamedTuple
from zipfile import ZipFile

from tools.sale_times import require, unique

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "artifacts/olist-public.zip"
OUT = ROOT / "results/zone-history.json"
PLAN = ROOT / "research/zone-history-plan.ko.md"
ZIP_SHA = "967e41e04fc306fe604e2a693f488995a8b41e5047418f8a5c8e4abd6deca784"
PLAN_SHA = "e58a3778b36dbbacc013408e8a545794765f7f3617934e95a8980906ff747827"
PIN = "f9c37f07f29e938a5ebe5d7a93a1d9b8cc79fe7b80ddb09b09cacd6f95a16134"
CREDIT = {
    "source": "Olist and collaborators, Brazilian E-Commerce Public Dataset by Olist",
    "url": "https://www.kaggle.com/olistbr/brazilian-ecommerce",
    "license": "https://creativecommons.org/licenses/by-nc-sa/4.0/",
    "changes": "Joined three files, selected delivered single-line orders and aggregated historical freight comparisons.",
    "use": "Non-commercial research. Aggregate adaptation under CC BY-NC-SA 4.0.",
}
HEADERS = {
    "orders": "order_id customer_id order_status order_purchase_timestamp order_approved_at order_delivered_carrier_date order_delivered_customer_date order_estimated_delivery_date",
    "customers": "customer_id customer_unique_id customer_zip_code_prefix customer_city customer_state",
    "order_items": "order_id order_item_id product_id seller_id shipping_limit_date price freight_value",
}
LEVELS = ("national", "state", "prefix", "buyer")
GAPS = ("one", "twoToSeven", "eightToThirty", "overThirty")
OUTCOMES = ("notDelivered", "notSingle", "invalid", "used")
NUMBERS = ("n", "exact", "under", "over", "absoluteCents")
SCENARIOS = ("deliveredByYesterday", "hindsight")


class Order(NamedTuple):
    seller: str
    product: str
    price: int
    state: str
    prefix: str
    buyer: str
    day: int
    delivered: int
    cost: int


def cents(value):
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]{1,2})?", value):
        return None
    whole, _, fraction = value.partition(".")
    return int(whole) * 100 + int(fraction.ljust(2, "0"))


def order(when, delivery, item, customer):
    _, product, seller, _, raw_price, raw_cost = item
    buyer, prefix, _, state = customer
    price, cost = cents(raw_price), cents(raw_cost)
    if not (
        product
        and seller
        and buyer
        and price
        and cost is not None
        and re.fullmatch("[A-Z]{2}", state)
        and re.fullmatch("[0-9]{1,5}", prefix)
    ):
        return None
    # The source does not specify offsets. Keep the original calendar days.
    stamp = r"[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}"
    if not re.fullmatch(stamp, when) or not re.fullmatch(stamp, delivery):
        return None
    try:
        start = datetime.fromisoformat(when)
        end = datetime.fromisoformat(delivery)
    except ValueError:
        return None
    if end < start:
        return None
    return Order(
        seller,
        product,
        price,
        state,
        prefix.zfill(5),
        buyer,
        start.toordinal(),
        end.toordinal(),
        cost,
    )


def index(rows):
    result = {}
    for key, *row in rows:
        require(key and key not in result)
        result[key] = row
    return result


def purchase_rows(orders, customers, items):
    people, purchases = index(customers), index(orders)
    by_order = defaultdict(list)
    lines = 0
    for key, *item in items:
        require(key in purchases)
        by_order[key].append(item)
        lines += 1
    counts = Counter(dict.fromkeys(OUTCOMES, 0))
    kept = []
    missing_delivery = 0
    for key, (who, status, when, _, _, delivery, _) in purchases.items():
        require(who in people)
        if status != "delivered":
            counts["notDelivered"] += 1
            continue
        rows = by_order.get(key, ())
        if len(rows) != 1 or rows[0][0] != "1":
            counts["notSingle"] += 1
            continue
        single = order(when, delivery, rows[0], people[who])
        if single is None:
            counts["invalid"] += 1
            missing_delivery += not delivery
            continue
        kept.append(single)
        counts["used"] += 1
    return kept, {
        "customers": len(people),
        "orders": len(purchases),
        "items": lines,
        "missingDeliveryAmongInvalid": missing_delivery,
        "outcomes": dict(counts),
    }


def read(archive, name):
    with (
        archive.open("olist_" + name + "_dataset.csv") as source,
        TextIOWrapper(source, encoding="utf-8", newline="") as stream,
    ):
        rows = csv.reader(stream, strict=True)
        names = HEADERS[name].split()
        require(next(rows) == names)
        for row in rows:
            require(len(row) == len(names))
            yield row


def groupings(orders, level):
    groups = defaultdict(list)
    for idx, row in enumerate(orders):
        groups[row[: 3 + level]].append(idx)
    return groups.values()


def prior(orders, groups, hindsight):
    """Emit a single rate per target or abstain on conflicts in the latest day."""
    predictions = [None] * len(orders)
    for group in groups:
        if len(group) < 2:
            continue
        targets = sorted(group, key=lambda i: orders[i].day)
        history = (
            targets if hindsight else sorted(group, key=lambda i: orders[i].delivered)
        )
        pos = latest = 0
        fees = set()
        for idx in targets:
            today = orders[idx].day
            while pos < len(history):
                source = orders[history[pos]]
                if (source.day if hindsight else source.delivered) >= today:
                    break
                pos += 1
                if source.day > latest:
                    latest, fees = source.day, set()
                if source.day == latest:
                    fees.add(source.cost)
            if len(fees) == 1:
                predictions[idx] = (today - latest, next(iter(fees)))
            elif fees:
                predictions[idx] = "conflict"
    return predictions


def age(gap):
    return GAPS[0 if gap == 1 else 1 if gap <= 7 else 2 if gap <= 30 else 3]


def metrics():
    return dict.fromkeys(NUMBERS, 0)


def score(counts, diff):
    counts["n"] += 1
    counts["exact" if diff == 0 else "under" if diff < 0 else "over"] += 1
    counts["absoluteCents"] += abs(diff)


def evaluate(orders, predictions):
    summary = {
        "noHistory": 0,
        "conflict": 0,
        "all": metrics(),
        "byAge": {k: metrics() for k in GAPS},
    }
    for row, value in zip(orders, predictions, strict=True):
        if value is None:
            summary["noHistory"] += 1
        elif value == "conflict":
            summary["conflict"] += 1
        else:
            gap, fee = value
            score(summary["all"], fee - row.cost)
            score(summary["byAge"][age(gap)], fee - row.cost)
    return summary


def paired(orders, left, right):
    a, b = metrics(), metrics()
    wins = dict.fromkeys(("both", "broadOnly", "narrowOnly", "neither"), 0)
    for row, l, r in zip(orders, left, right, strict=True):
        if not isinstance(l, tuple) or not isinstance(r, tuple):
            continue
        x, y = l[1] - row.cost, r[1] - row.cost
        score(a, x)
        score(b, y)
        key = (
            ("both" if y == 0 else "broadOnly")
            if x == 0
            else ("narrowOnly" if y == 0 else "neither")
        )
        wins[key] += 1
    return {"broad": a, "narrow": b, "correct": wins}


def analyze(orders):
    groups = {}
    predictions = {k: {} for k in SCENARIOS}
    for i, name in enumerate(LEVELS):
        merged = groupings(orders, i)
        repeated = [g for g in merged if len({orders[k].day for k in g}) > 1]
        groups[name] = {
            "count": len(merged),
            "multipleDays": len(repeated),
            "varied": sum(len({orders[k].cost for k in g}) > 1 for g in repeated),
        }
        for scenario in SCENARIOS:
            predictions[scenario][name] = prior(orders, merged, scenario == "hindsight")
    return {
        "groups": groups,
        "scenarios": {
            name: {
                "levels": {k: evaluate(orders, v) for k, v in pred.items()},
                "common": {
                    a + "-" + b: paired(orders, pred[a], pred[b])
                    for a, b in combinations(LEVELS, 2)
                },
            }
            for name, pred in predictions.items()
        },
    }


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def calculate():
    require(digest(SOURCE) == ZIP_SHA and digest(PLAN) == PLAN_SHA)
    with ZipFile(SOURCE) as archive:
        require(len(set(archive.namelist())) == len(archive.namelist()))
        orders, counts = purchase_rows(*(read(archive, k) for k in HEADERS))
    times = [row.day for row in orders]
    return {
        "credit": CREDIT,
        "sourceSha256": ZIP_SHA,
        "planSha256": PLAN_SHA,
        "counts": counts,
        "purchaseDates": [
            datetime.fromordinal(day).date().isoformat()
            for day in (min(times), max(times))
        ],
        **analyze(orders),
    }


def natural(n):
    return type(n) is int and n >= 0


def check_numbers(row):
    require(set(row) == set(NUMBERS) and all(natural(n) for n in row.values()))
    require(row["n"] == row["exact"] + row["under"] + row["over"])
    require(row["absoluteCents"] >= row["n"] - row["exact"])
    require((row["absoluteCents"] == 0) == (row["exact"] == row["n"]))


def check(document):
    require(
        set(document)
        == {
            "credit",
            "sourceSha256",
            "planSha256",
            "counts",
            "purchaseDates",
            "groups",
            "scenarios",
        }
    )
    require(document["credit"] == CREDIT)
    require(
        document["sourceSha256"] == ZIP_SHA
        and document["planSha256"] == digest(PLAN) == PLAN_SHA
    )
    require(document["purchaseDates"] == ["2016-10-03", "2018-08-29"])
    counts = document["counts"]
    require(
        set(counts)
        == {"customers", "orders", "items", "outcomes", "missingDeliveryAmongInvalid"}
    )
    require(all(natural(n) for k, n in counts.items() if k != "outcomes"))
    require(
        counts["orders"] == counts["customers"] == 99441 and counts["items"] == 112650
    )
    outcome = counts["outcomes"]
    require(set(outcome) == set(OUTCOMES) and all(natural(n) for n in outcome.values()))
    require(sum(outcome.values()) == counts["orders"])
    require(counts["missingDeliveryAmongInvalid"] <= outcome["invalid"])
    used = outcome["used"]
    require(0 < used <= counts["items"])
    groups, scenarios = document["groups"], document["scenarios"]
    require(set(groups) == set(LEVELS) and set(scenarios) == set(SCENARIOS))
    previous = 0
    for key in LEVELS:
        row = groups[key]
        require(
            set(row) == {"count", "multipleDays", "varied"}
            and all(natural(n) for n in row.values())
        )
        require(previous <= row["count"] <= used)
        require(
            row["varied"]
            <= row["multipleDays"]
            <= min(row["count"], used - row["count"])
        )
        previous = row["count"]
    pairs = list(combinations(LEVELS, 2))
    for panel in scenarios.values():
        require(set(panel) == {"levels", "common"})
        levels, common = panel["levels"], panel["common"]
        require(
            set(levels) == set(LEVELS)
            and set(common) == {a + "-" + b for a, b in pairs}
        )
        previous = 0
        for key in LEVELS:
            values = levels[key]
            require(set(values) == {"noHistory", "conflict", "byAge", "all"})
            require(natural(values["noHistory"]) and natural(values["conflict"]))
            require(values["noHistory"] >= max(previous, groups[key]["count"]))
            previous = values["noHistory"]
            require(set(values["byAge"]) == set(GAPS))
            for summary in [values["all"], *values["byAge"].values()]:
                check_numbers(summary)
            require(
                values["noHistory"] + values["conflict"] + values["all"]["n"] == used
            )
            for number in NUMBERS:
                require(
                    sum(row[number] for row in values["byAge"].values())
                    == values["all"][number]
                )
        for a, b in pairs:
            pair = common[a + "-" + b]
            require(set(pair) == {"broad", "narrow", "correct"})
            left, right, wins = pair["broad"], pair["narrow"], pair["correct"]
            for k, subset in ((a, left), (b, right)):
                check_numbers(subset)
                require(
                    all(subset[field] <= levels[k]["all"][field] for field in NUMBERS)
                )
            require(
                set(wins) == {"both", "neither", "broadOnly", "narrowOnly"}
                and all(natural(n) for n in wins.values())
            )
            require(left["n"] == right["n"] == sum(wins.values()))
            require(left["exact"] == wins["both"] + wins["broadOnly"])
            require(right["exact"] == wins["both"] + wins["narrowOnly"])
            # A narrower successful match always has broader history, but
            # the most recent day for the broader scope can have a conflict.
            require(right["n"] + levels[a]["conflict"] >= levels[b]["all"]["n"])
    for key in LEVELS:
        available, future = (scenarios[k]["levels"][key] for k in SCENARIOS)
        require(available["noHistory"] >= future["noHistory"])


def verified():
    require(digest(OUT) == PIN)
    data = json.loads(OUT.read_bytes(), object_pairs_hook=unique)
    check(data)
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--crosscheck",
        action="store_true",
        help="Recompute from the original Olist ZIP in artifacts.",
    )
    args = parser.parse_args()
    data = verified()
    if args.crosscheck:
        require(data == calculate())
        print(
            "Recomputed all four matching levels and six paired comparisons for both cutoffs from the Olist archive."
        )
    else:
        print("Checked the anonymized Olist aggregates without the original archive.")


if __name__ == "__main__":
    main()
