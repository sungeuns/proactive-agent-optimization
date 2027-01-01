"""Recipient-tick transport with and without permission to stop on first success."""

import argparse
import json
from collections import Counter
from pathlib import Path

from tools.sale_times import require, unique

from . import stow_demand as demand
from .fold import digest

PLAN = demand.PLAN.with_name("stow-frontier-plan.ko.md")
OUT = demand.OUT.with_name("stow-frontier.json")
PIN = "db54a6ee5bf216486c60ccf8e98889e42cabe6fc75ca68cd26104f94f2875144"
WIDTHS = (1, 16, 0)
STREAMS = ("all", "cancel", "ideal", "broadcast")


def series(item, high, slots, free):
    limit = high * 95 // 100
    ledger = demand.basis.announcements(slots, item, free, 0, 1)
    quotes = [(t, amount) for t, _, _, amount, *_ in ledger]
    posted = [
        t
        for t, value, rank in demand.anchor.old.rank(quotes)
        if value <= limit and rank <= 2
    ]
    return quotes, posted


def count_groups(out, name, counts, multiplicity=1):
    for width in WIDTHS:
        out[name + "_" + str(width)] += multiplicity * sum(
            demand.pack(n, width) for n in counts.values()
        )


def replay(cohorts, daily, slots, free):
    active = {item for cohort in cohorts for item, _ in cohort}
    catalog = demand.anchor.anchors(daily, {item for day in daily for item in day})
    out = Counter(
        products=len(catalog),
        buyers=len(cohorts),
        first=0,
        second=0,
        successful_buyers=0,
        pairs=0,
    )
    whole = Counter()
    lookup = {}
    for item, (high, _, _) in catalog.items():
        quotes, posted = series(item, high, slots, item in free)
        whole.update(posted)
        if item in active:
            lookup[item] = (quotes, posted)
    out["posts"] = sum(whole.values())
    out["ticks"] = len(whole)
    count_groups(out, "broadcast", whole, len(cohorts))
    for cohort in cohorts:
        require(cohort and len(cohort) == len({item for item, _ in cohort}))
        grouped = {k: Counter() for k in ("all", "cancel", "ideal")}
        for item, cap in cohort:
            require(item in lookup and 0 <= cap <= catalog[item][0] * 95 // 100)
            out["pairs"] += 1
            quotes, posted = lookup[item]
            due = [t for t, value in quotes if value <= cap]
            require(set(due[:2]) <= set(posted))
            grouped["all"].update(posted)
            # Stop only after a successful individual quote, never before it.
            first = due[0] if due else len(slots)
            grouped["cancel"].update(t for t in posted if t <= first)
            if due:
                out["first"] += 1
                out["second"] += int(len(due) > 1)
                grouped["ideal"][first] += 1
        out["successful_buyers"] += int(bool(grouped["ideal"]))
        for method, events in grouped.items():
            count_groups(out, method, events)
    return dict(out)


def monthly(root, month):
    cohorts, daily, slots = demand.read(root, month)
    free = {
        item
        for item in {i for day in daily for i in day}
        if demand.source.lead.pool.assignment("unsignalled-products", item)[0] < 5
    }
    result = replay(cohorts, daily, slots, free)
    print(month, result, flush=True)
    return result


def sources():
    return {
        p.name: digest(p)
        for p in (PLAN, demand.OUT, demand.anchor.OUT, Path(demand.__file__))
    }


def build(root):
    return {
        "sources": sources(),
        "months": {m: monthly(root, m) for m in demand.basis.MONTHS},
    }


def costs(base, row, width, n, local):
    """Equal setup and cart prices on both sides, plus a perfect-fee polling control."""
    require(
        type(width) is int and width in WIDTHS and type(n) is int and n in (1, 2, 3)
    )
    require(type(local) is bool)
    require(all(base[k] == row[k] for k in ("pairs", "first", "second", "buyers")))
    suffix = "_" + str(width)
    register = 0 if local else base["register" + suffix]
    common = register + base["first"] * n
    seller = base["seller"] * n
    known = common + base["reads" + suffix]
    result = {"register": register, "poll": known + base["learn"] * n, "known": known}
    for key in STREAMS:
        result[key] = common + seller + row[key + suffix]
    result["extra"] = result["cancel"] + row["first"]
    result["together"] = result["cancel"] + row["ideal" + suffix]
    return result


def check(data):
    require(set(data) == {"sources", "months"} and data["sources"] == sources())
    require(tuple(data["months"]) == demand.basis.MONTHS)
    old = demand.load()["months"]
    reference = demand.anchor.load()["months"]
    for month, row in data["months"].items():
        require(
            set(row)
            == {
                "products",
                "buyers",
                "first",
                "second",
                "successful_buyers",
                "pairs",
                "posts",
                "ticks",
            }
            | {name + "_" + str(w) for name in STREAMS for w in WIDTHS}
        )
        require(all(type(v) is int and v >= 0 for v in row.values()))
        base = old[month]
        require(row["products"] == reference[month]["catalog"]["valid"])
        require(base["posts_five"] <= row["posts"] <= row["products"] * row["ticks"])
        require(row["ticks"] <= demand.anchor.N)
        require(row["broadcast_1"] == row["posts"] * row["buyers"])
        require(row["broadcast_0"] == row["ticks"] * row["buyers"])
        require(row["ideal_1"] == row["first"])
        require(row["successful_buyers"] <= min(row["buyers"], row["ideal_0"]))
        for method in STREAMS:
            a, b, c = [row[method + "_" + str(w)] for w in WIDTHS]
            require(a >= b >= c and 16 * b >= a)
        for w in WIDTHS:
            suffix = "_" + str(w)
            require(
                row["ideal" + suffix]
                <= row["cancel" + suffix]
                <= row["all" + suffix]
                <= row["broadcast" + suffix]
            )
            require(row["all" + suffix] == base["five" + suffix])
            for n in (1, 2, 3):
                for local in (True, False):
                    bill = costs(base, row, w, n, local)
                    require(bill["cancel"] <= bill["together"] <= bill["extra"])
    return demand.totals(data)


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
    base = demand.totals(demand.load())
    row = demand.totals(data)
    print(row)
    for w in (16, 0):
        for local in (False, True):
            for n in (3, 2, 1):
                print(w, local, n, costs(base, row, w, n, local))


if __name__ == "__main__":
    main()
