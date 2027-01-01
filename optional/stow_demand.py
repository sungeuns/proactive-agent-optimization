"""How much same-shopper, same-tick packing can actually save on four archived months."""

import argparse
import csv
import gzip
import json
from collections import Counter, defaultdict
from pathlib import Path

from tools.sale_times import require, unique

from . import basis_demand as basis
from . import rebound_anchor as anchor
from . import unsignalled_history as source
from .fold import digest

PLAN = anchor.PLAN.with_name("stow-demand-plan.ko.md")
OUT = anchor.OUT.with_name("stow-demand.json")
PIN = "c05fa042ef77ae5599374ef8fa28ccc97e6ae7eeccb2f13d5fb9ae84c1396664"
WIDTHS = (1, 4, 16, 0)
POLICIES = ("drop", "five")
BINS = ("register", "reads", *POLICIES)


def enroll(people, daily):
    """Drop identifiers after forming disjoint lists of one shopper's enrolled items."""
    cohorts = []
    for owner, items in people.items():
        if source.lead.pool.assignment("counter-participation", owner)[0] >= 10:
            continue
        cohort = []
        for item, bits in items.items():
            if bits >= 1024 or bits.bit_count() < 2:
                continue
            base = daily[bits.bit_length() - 1][item]
            cap = source.amount(base, 0) * 95 // 100
            already = source.amount(daily[9].get(item, 0), 0)
            if base and not 0 < already <= cap:
                cohort.append((item, cap))
        if cohort:
            cohorts.append(cohort)
    return cohorts


def read(root, month):
    path = root / (month + ".csv.gz")
    require(digest(path) == source.lead.board.MONTHS[month])
    daily = [{} for _ in range(10)]
    slots = [{} for _ in range(anchor.N)]
    people = defaultdict(dict)
    with gzip.open(path, "rt", newline="") as f:
        rows = csv.reader(f)
        require(next(rows) == source.lead.pool.HEADER.split(","))
        for stamp, event, sku, _, _, _, value, owner, _ in rows:
            day = int(stamp[8:10])
            if day > 27 or event != "view" and not (day <= 10 and event == "purchase"):
                continue
            item = int(sku)
            if day <= 10:
                visits = people[int(owner)]
                visits[item] = visits.get(item, 0) | (
                    1024 if event == "purchase" else 1 << (day - 1)
                )
            if event == "view":
                bucket = (
                    daily[day - 1]
                    if day <= 10
                    else slots[(day - 11) * 4 + int(stamp[11:13]) // 6]
                )
                source.merge(bucket, item, source.lead.pool.cents(value))
    return enroll(people, daily), daily, slots


def pack(size, width):
    require(type(size) is int and size >= 0 and width in WIDTHS and type(width) is int)
    return int(bool(size)) if width == 0 else (size + width - 1) // width


def tally(cohorts, daily, slots, free):
    """Aggregate only. Even the unlimited pack never crosses a shopper or tick."""
    skus = {item for cohort in cohorts for item, _ in cohort}
    highs = anchor.anchors(daily, skus)
    plans = {}
    out = Counter(
        buyers=len(cohorts),
        single=0,
        pairs=0,
        products=len(skus),
        first=0,
        second=0,
        learn=0,
    )
    for item in skus:
        price_rows = basis.announcements(slots, item, item in free, 0, 1)
        high = highs[item][0]
        book = list(anchor.old.rank((r[0], r[3]) for r in price_rows))
        sends = {
            k: {t for t, amount, order in book if amount <= top and order <= 2}
            for k, top in (("drop", high - 1), ("five", high * 95 // 100))
        }
        plans[item] = price_rows, sends
        for k in POLICIES:
            out["posts_" + k] += len(sends[k])
    for cohort in cohorts:
        require(cohort and len(cohort) == len({item for item, _ in cohort}))
        out["pairs"] += len(cohort)
        out["single"] += int(len(cohort) == 1)
        ticks = {key: Counter() for key in BINS}
        ticks["register"][0] = len(cohort)
        for item, cap in cohort:
            rows, sends = plans[item]
            require(cap <= highs[item][0] * 95 // 100)
            goals = [t for t, _, _, total, *_ in rows if total <= cap][:2]
            out["first"] += int(bool(goals))
            out["second"] += int(len(goals) > 1)
            for k, sent in sends.items():
                require(set(goals) <= sent)
                ticks[k].update(sent)
            # Stop the read stream on first eligibility. Missing slots also cost requests.
            ticks["reads"].update(range(goals[0] + 1 if goals else len(slots)))
            learned = set()
            for t, floor, group, total, *_ in rows:
                if total <= cap:
                    break
                if floor <= cap:
                    learned.add(group)
            out["learn"] += len(learned)
        for key, block in ticks.items():
            for width in WIDTHS:
                out[key + "_" + str(width)] += sum(
                    pack(n, width) for n in block.values()
                )
    return dict(out)


def monthly(root, month):
    cohorts, daily, slots = read(root, month)
    free = {
        item
        for cohort in cohorts
        for item, _ in cohort
        if source.lead.pool.assignment("unsignalled-products", item)[0] < 5
    }
    row = tally(cohorts, daily, slots, free)
    row["seller"] = basis.load()[month]["waiver"]["full"]["1"][1]
    print(month, row, flush=True)
    return row


def sources():
    return {
        p.name: digest(p)
        for p in (
            PLAN,
            anchor.OUT,
            basis.OUT,
            Path(basis.__file__),
            Path(anchor.__file__),
            Path(source.__file__),
            Path(anchor.old.__file__),
        )
    }


def build(root):
    return {
        "sources": sources(),
        "months": {month: monthly(root, month) for month in basis.MONTHS},
    }


def totals(data):
    result = Counter()
    for cell in data["months"].values():
        result.update(cell)
    return dict(result)


def costs(row, width, registration):
    """Per-item final quote counts cannot be packed along with public reads."""
    require(width in WIDTHS and type(width) is int)
    suffix = "_" + str(width)
    fees = {
        "cart": 3 * row["pairs"],
        "one": row["pairs"],
        "batch": row["register" + suffix],
        "local": 0,
    }
    require(registration in fees)
    register = fees[registration]
    common = register + 3 * row["first"]
    direct = common + 3 * row["learn"]
    result = {
        "registration": register,
        "poll": direct + row["reads_1"],
        "batched": direct + row["reads" + suffix],
    }
    for key in POLICIES:
        result[key] = common + 3 * row["seller"] + row[key + suffix]
    return result


def check(data):
    require(set(data) == {"sources", "months"} and data["sources"] == sources())
    require(tuple(data["months"]) == basis.MONTHS)
    old = anchor.load()["months"]
    demand = basis.load()
    for month, row in data["months"].items():
        require(
            set(row)
            == {
                "buyers",
                "single",
                "pairs",
                "products",
                "first",
                "second",
                "learn",
                "posts_drop",
                "posts_five",
                "seller",
            }
            | {k + "_" + str(w) for k in BINS for w in WIDTHS}
        )
        require(all(type(n) is int and n >= 0 for n in row.values()))
        require(row["single"] <= row["buyers"] == row["register_0"])
        require(2 * row["buyers"] - row["single"] <= row["pairs"] == row["register_1"])
        state = demand[month]["waiver"]
        for key, prior in [
            ("pairs", "pairs"),
            ("products", "products"),
            ("first", "hits"),
            ("learn", "learn"),
            ("reads_1", "reads"),
        ]:
            require(row[key] == state["often"]["counts"][prior])
        require(row["seller"] == state["full"]["1"][1])
        for key in POLICIES:
            before = old[month]["often"]["policies"][key]
            require(
                row[key + "_1"] == before["attempts"]
                and row["posts_" + key] == before["posts"]
            )
            require(row["first"] == before["first"] and row["second"] == before["both"])
        for key in BINS:
            a, b, c, d = (row[key + "_" + str(w)] for w in WIDTHS)
            require(a >= b >= c >= d and a <= 4 * b and b <= 4 * c)
        for width in WIDTHS:
            require(row["drop_" + str(width)] >= row["five_" + str(width)])
            require(row["reads_" + str(width)] >= row["register_" + str(width)])
    row = totals(data)
    require(
        [row[k] for k in ("pairs", "first", "second", "seller")]
        == [8697, 1300, 1251, 48]
    )
    require(
        costs(row, 1, "cart")
        == {
            "registration": 26091,
            "poll": 604768,
            "batched": 604768,
            "drop": 34638,
            "five": 33013,
        }
    )
    return row


def load():
    require(digest(OUT) == PIN)
    data = json.loads(OUT.read_text(), object_pairs_hook=unique)
    check(data)
    return data


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cosmetics", type=Path)
    args = p.parse_args()
    data = load()
    if args.cosmetics:
        require(build(args.cosmetics) == data)
    row = totals(data)
    print(
        "Shopper months, singletons, pairs", row["buyers"], row["single"], row["pairs"]
    )
    print(
        "width enrollment registration poll batched drop five; room for 100x vs batched"
    )
    for width in WIDTHS:
        for kind in ("cart", "one", "batch", "local"):
            detail = costs(row, width, kind)
            print(
                width,
                kind,
                *detail.values(),
                *(detail["batched"] // 100 - detail[k] for k in POLICIES),
            )


if __name__ == "__main__":
    main()
