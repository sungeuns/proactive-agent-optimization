"""Offline, noncommercial Olist analysis. Retain only anonymous rank/eligibility counts."""

import hashlib
import json
import sys
from bisect import bisect_right, insort
from collections import Counter, defaultdict
from fractions import Fraction
from typing import NamedTuple
from zipfile import ZipFile

from . import zone_history as prior

ROOT = prior.ROOT
PLAN = ROOT / "research/catch-fare-history-plan.ko.md"
FILE = ROOT / "results/measured/catch-fare-history.json"
PLAN_ID = "2e053b6f6e30caaa11eccea8c9886fef6a44fbec0c9cb40dcb75d6773832a86b"
PIN = "c27860d98b2e26c1fff15ef50b21b65c783587f488671a3a0104d326204b2866"
CAPS = ("110", "120", "150", "R100")
METHODS = (
    "line",
    "unit",
    "minimum",
    "median",
    "regional_min",
    "regional_median",
    "rate",
    "rate_price",
    "reverse_tie",
    "oracle",
)
FILTERS = METHODS[2:6]
CREDIT = prior.CREDIT | {
    "changes": "Joined order, customer and item tables. Counted anonymous candidate ranks and eligibility for synthetic caps. No raw rows included."
}


def need(condition):
    if not condition:
        raise ValueError("Unexpected historical freight input")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def encode(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()


class Item(NamedTuple):
    day: int
    delivered: int
    seller: str
    product: str
    state: str
    price: int
    fee: int


def collect(archive):
    people = prior.index(prior.read(archive, "customers"))
    orders = prior.index(prior.read(archive, "orders"))
    groups = defaultdict(list)
    n = 0
    for k, *item in prior.read(archive, "order_items"):
        need(k in orders and int(item[0]) == len(groups[k]) + 1)
        groups[k].append(item)
        n += 1
    counts = Counter(customers=len(people), orders=len(orders), lines=n)
    history = []
    examples = []
    for k, (person, status, stamp, _, _, end, _) in orders.items():
        if status != "delivered":
            counts["not_delivered"] += 1
            continue
        lines = groups[k]
        rows = []
        for line in lines:
            record = prior.order(stamp, end, line, people[person])
            if record is None:
                break
            rows.append(
                Item(
                    record.day,
                    record.delivered,
                    record.seller,
                    record.product,
                    record.state,
                    record.price,
                    record.cost,
                )
            )
        if not rows or len(rows) != len(lines):
            counts["invalid"] += 1
        elif len({x.product for x in rows}) != len(rows):
            counts["repeated_product"] += 1
        elif len(rows) == 1:
            counts["single"] += 1
            history.append(rows[0])
        else:
            label = "same" if len({r.seller for r in rows}) == 1 else "mixed"
            counts[label] += 1
            counts[label + "_items"] += len(rows)
            examples.append((label, rows))
    return counts, history, examples


def keys(x):
    return (
        (x.seller, x.product, x.state),
        ("region", x.seller, x.state),
        (x.seller, x.product),
        (x.seller,),
        (),
    )


def estimates(rows, history, cap):
    hints = []
    for x in rows:
        levels = keys(x)
        sku = history.get(levels[2], ())
        area = next((history[k] for k in levels if history.get(k)), ())
        rate = (
            Fraction(bisect_right(area, cap - x.price), len(area))
            if area
            else Fraction(1, 2)
        )
        hints.append(
            (
                x.price + (sku[0] if sku else 0),
                x.price + (sku[(len(sku) - 1) // 2] if sku else 0),
                x.price + (area[0] if area else 0),
                x.price + (area[(len(area) - 1) // 2] if area else 0),
                rate,
            )
        )
    return hints


def truth(enabled):
    return sum(1 << i for i, v in enumerate(enabled) if v)


def signature(rows, history, cap):
    group = [x for x in rows if x.price <= cap]
    flags = truth(x.price + x.fee <= cap for x in group)
    missing = truth(keys(x)[2] not in history for x in group)
    narrow = truth(keys(x)[0] not in history for x in group)
    estimates_now = estimates(group, history, cap)
    n = len(group)
    ranks = [tuple(range(n)), tuple(sorted(range(n), key=lambda i: group[i].price))]
    allowed = []
    for j in range(len(FILTERS)):
        ranks.append(tuple(sorted(range(n), key=lambda i, j=j: estimates_now[i][j])))
        allowed.append(sum(cost[j] <= cap for cost in estimates_now))
    ranks.append(tuple(sorted(range(n), key=lambda i: -estimates_now[i][4])))
    ranks.append(
        tuple(sorted(range(n), key=lambda i: (-estimates_now[i][4], group[i].price)))
    )
    ranks.append(tuple(sorted(range(n), key=lambda i: (group[i].price, -i))))
    ranks.append(tuple(sorted(range(n), key=lambda i: group[i].price + group[i].fee)))
    return flags, missing, narrow, tuple(ranks), tuple(allowed)


def profiles(single, examples):
    train = sorted(single, key=lambda x: x.delivered)
    index = 0
    history = defaultdict(list)
    result = Counter()
    targets = [*examples, *[("single", [x]) for x in single]]
    for label, rows in sorted(targets, key=lambda v: v[1][0].day):
        today = rows[0].day
        while index < len(train) and train[index].delivered < today:
            x = train[index]
            for key in keys(x):
                insort(history[key], x.fee)
            index += 1
        for scenario in CAPS:
            cap = (
                10000
                if scenario == "R100"
                else min(x.price for x in rows) * int(scenario) // 100
            )
            result[(label, scenario, *signature(rows, history, cap))] += 1
    return [[*key, n] for key, n in sorted(result.items())]


def extract():
    need(digest(prior.SOURCE) == prior.ZIP_SHA)
    with ZipFile(prior.SOURCE) as archive:
        counts, singles, examples = collect(archive)
    return {"audit": dict(counts), "profiles": profiles(singles, examples)}


def offers(row, method, hard=False, rescue=0):
    idx = METHODS.index(method)
    order = row[5][idx]
    if hard:
        need(method in FILTERS)
        order = order[: row[6][idx - 2] + rescue]
    return order


def score(rows, method, budget=None, hard=False, rescue=0):
    need(type(rescue) is int and rescue >= 0 and (hard or not rescue))
    need(budget is None or (type(budget) is int and budget > 0))
    total = Counter(
        dict.fromkeys(
            (
                "groups",
                "valid",
                "items",
                "eligible",
                "first",
                "quotes",
                "available",
                "found",
                "blocked",
                "lost",
                "single_miss",
            ),
            0,
        )
    )
    for row in rows:
        flags, n = row[2], row[-1]
        order = offers(row, method, hard, rescue)
        selected = order[:budget]
        hits = [i for i, j in enumerate(selected, 1) if flags & (1 << j)]
        total.update(
            groups=n,
            valid=n * bool(flags),
            items=n * len(row[5][0]),
            eligible=n * flags.bit_count(),
            first=n * bool(hits),
            quotes=n * (hits[0] if hits else len(selected)),
            available=n * len(selected),
            found=n * len(hits),
            blocked=n * (len(row[5][0]) - len(order)),
            lost=n * (flags.bit_count() - len(hits)),
            single_miss=n * bool(flags and not hits),
        )
    return dict(total)


def select(doc, scenario="120", labels=("same", "mixed")):
    need(scenario in CAPS)
    return [
        r for r in doc["evidence"]["profiles"] if r[0] in labels and r[1] == scenario
    ]


def summary(doc):
    rows = select(doc)
    return {
        "audit": doc["evidence"]["audit"],
        "first": {m: score(rows, m, 1)["first"] for m in METHODS},
        "full": score(rows, "unit"),
        "hard": score(rows, "regional_min", hard=True),
    }


def report(doc):
    """Regenerate the report tables, including post-plan sensitivity checks."""
    rows = select(doc)
    cohorts = {
        "same_seller": [r for r in rows if r[0] == "same"],
        "multiple_sellers": [r for r in rows if r[0] == "mixed"],
        "all_sku": [r for r in rows if not r[3]],
        "missing_sku": [r for r in rows if r[3]],
        "all_sku_state": [r for r in rows if not r[4]],
        "missing_sku_state": [r for r in rows if r[4]],
        "mixed_results": [r for r in rows if 0 < r[2].bit_count() < len(r[5][0])],
    }
    cohorts.update({cap: select(doc, cap) for cap in CAPS})

    def first_by_group(group):
        return {
            "groups": sum(r[-1] for r in group),
            "valid": sum(r[-1] for r in group if r[2]),
            "first": {m: score(group, m, 1)["first"] for m in METHODS},
        }

    def differences(method):
        # Identify actual paired gains and losses, even if net change is zero.
        def hit(row, name):
            return (row[2] >> offers(row, name)[0]) & 1

        counts = Counter()
        for r in rows:
            counts[hit(r, method) - hit(r, "unit")] += r[-1]
        return {"improved": counts[1], "worse": counts[-1], "equal": counts[0]}

    return {
        "ranking": {
            m: {str(b or "all"): score(rows, m, b) for b in (1, 2, None)}
            for m in METHODS
        },
        "versus_unit": {m: differences(m) for m in METHODS},
        "rescued": {
            m: {str(k): score(rows, m, hard=True, rescue=k) for k in range(3)}
            for m in FILTERS
        },
        "groups": {key: first_by_group(group) for key, group in cohorts.items()},
        "single": {
            cap: {
                m: score(select(doc, cap, ("single",)), m, hard=True) for m in FILTERS
            }
            for cap in CAPS
        },
    }


def validate(evidence):
    need(set(evidence) == {"audit", "profiles"})
    a = evidence["audit"]
    need(
        set(a)
        == {
            "customers",
            "orders",
            "lines",
            "not_delivered",
            "invalid",
            "repeated_product",
            "single",
            "same",
            "mixed",
            "same_items",
            "mixed_items",
        }
    )
    need(all(type(x) is int and x > 0 for x in a.values()))
    need(
        a["single"]
        + a["same"]
        + a["mixed"]
        + a["invalid"]
        + a["repeated_product"]
        + a["not_delivered"]
        == a["orders"]
    )
    counts = Counter()
    sizes = Counter()
    previous = None
    for r in evidence["profiles"]:
        label, scenario, mask, missing, narrow, ranks, limits, n = r
        need(previous is None or previous < r[:-1])
        previous = r[:-1]
        need(
            label in ("same", "mixed", "single")
            and scenario in CAPS
            and type(n) is int
            and n > 0
        )
        length = len(ranks[0])
        need(0 <= length <= 25 and (scenario == "R100" or length >= 1))
        need(label != "single" or length <= 1)
        need(len(ranks) == len(METHODS) and len(limits) == len(FILTERS))
        need(
            all(
                type(i) is int and 0 <= i < 1 << length for i in (mask, missing, narrow)
            )
        )
        need(missing & ~narrow == 0)
        need(all(sorted(order) == list(range(length)) for order in ranks))
        need(ranks[0] == list(range(length)))
        need(all(type(k) is int and 0 <= k <= length for k in limits))
        need(limits[0] >= limits[1] and limits[2] >= limits[3])
        need(all(mask >> j & 1 for j in ranks[-1][: mask.bit_count()]))
        for j in (0, 1):
            need(all(not (missing & (1 << i)) for i in ranks[2 + j][limits[j] :]))
        counts[label, scenario] += n
        sizes[label, scenario] += length * n
    for label in ("same", "mixed", "single"):
        items = a["single"] if label == "single" else a[label + "_items"]
        for cap in CAPS:
            need(counts[label, cap] == a[label])
            need(sizes[label, cap] <= items)


def build():
    need(digest(PLAN) == PLAN_ID)
    ev = json.loads(encode(extract()))
    validate(ev)
    return {"credit": CREDIT, "archive": prior.ZIP_SHA, "plan": PLAN_ID, "evidence": ev}


def verify(doc):
    need(
        digest(PLAN) == PLAN_ID
        and set(doc) == {"credit", "archive", "plan", "evidence"}
    )
    need(
        doc["credit"] == CREDIT
        and doc["archive"] == prior.ZIP_SHA
        and doc["plan"] == PLAN_ID
    )
    validate(doc["evidence"])
    need(hashlib.sha256(encode(doc["evidence"])).hexdigest() == PIN)
    return summary(doc)


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--replay"], ["--report"]))
    saved = json.loads(FILE.read_bytes())
    if sys.argv[1:] == ["--replay"]:
        need(encode(build()) == encode(saved))
    result = verify(saved)
    print(encode(report(saved) if sys.argv[1:] == ["--report"] else result).decode())
