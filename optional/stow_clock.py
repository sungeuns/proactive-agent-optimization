"""Bound the availability of a same-session checkout precondition at the first price hit."""

import argparse
import csv
import gzip
import json
from collections import Counter, defaultdict
from pathlib import Path

from tools.sale_times import require, unique

from . import stow_demand as demand
from . import stow_frontier as frontier
from .fold import digest

SOURCE = demand.source
PLAN = demand.PLAN.with_name("stow-clock-plan.ko.md")
OUT = demand.OUT.with_name("stow-clock.json")
PIN = "bdb40c30f54b252d88a79b0fd448406632d51f4cc56c1501bcfaf743a8bcd863"
SCENES = ("initial", "prior_view")
N = 68


def enroll(root, month):
    path = root / (month + ".csv.gz")
    require(digest(path) == SOURCE.lead.board.MONTHS[month])
    people = defaultdict(dict)
    views = defaultdict(int)
    daily = [{} for _ in range(10)]
    slots = [{} for _ in range(N)]
    with gzip.open(path, "rt", newline="") as stream:
        reader = csv.reader(stream)
        require(next(reader) == SOURCE.lead.pool.HEADER.split(","))
        for stamp, event, product, _, _, _, price, person, _ in reader:
            day = int(stamp[8:10])
            if day > 27 or event != "view" and not (day <= 10 and event == "purchase"):
                continue
            sku, owner = int(product), int(person)
            if day <= 10:
                buyer = people[owner]
                buyer[sku] = buyer.get(sku, 0) | (
                    1024 if event == "purchase" else 1 << (day - 1)
                )
                row = daily[day - 1]
            else:
                tick = (day - 11) * 4 + int(stamp[11:13]) // 6
                views[owner] |= 1 << tick
                row = slots[tick]
            if event == "view":
                SOURCE.merge(row, sku, SOURCE.lead.pool.cents(price))
    cohorts = []
    for owner, products in people.items():
        result = demand.enroll({owner: products}, daily)
        if result:
            cohorts.append((result[0], views.get(owner, 0)))
    return cohorts, slots


def age(tick, mask):
    """Time in 6h units since the last fully observed return, or start of enrollment."""
    return tick - (mask & ((1 << tick) - 1)).bit_length()


def count(cohorts, slots):
    paths = {}
    item = {k: [0] * N for k in SCENES}
    grouped = {k: [0] * N for k in SCENES}
    second = 0
    for cohort, mask in cohorts:
        found = Counter()
        for sku, cap in cohort:
            if sku not in paths:
                free = SOURCE.lead.pool.assignment("unsignalled-products", sku)[0] < 5
                paths[sku] = [
                    (r[0], r[3])
                    for r in demand.basis.announcements(slots, sku, free, 0, 1)
                ]
            due = [t for t, p in paths[sku] if p <= cap]
            if due:
                found[due[0]] += 1
                second += int(len(due) > 1)
        for tick, n in found.items():
            for k, m in (("initial", 0), ("prior_view", mask)):
                gap = age(tick, m)
                item[k][gap] += n
                grouped[k][gap] += 1
    return {"items": item, "groups": grouped, "second": second}


def monthly(root, month):
    result = count(*enroll(root, month))
    print(
        month,
        sum(result["items"]["initial"]),
        sum(result["items"]["prior_view"][:4]),
        flush=True,
    )
    return result


def build(root):
    return {
        "plan": digest(PLAN),
        "demand": digest(demand.OUT),
        "frontier": digest(frontier.OUT),
        "months": {m: monthly(root, m) for m in demand.basis.MONTHS},
    }


def totals(data):
    return {
        k: {
            s: [sum(r[k][s][i] for r in data["months"].values()) for i in range(N)]
            for s in SCENES
        }
        for k in ("items", "groups")
    }


def charges(row, hours, edge, kind, source):
    require(
        hours in (12, 24)
        and edge in (0, 1)
        and kind in ("groups", "items")
        and source in SCENES
    )
    extra = sum(f for i, f in enumerate(row[kind][source]) if (i + edge) * 6 >= hours)
    return extra, 310525 + extra, 2556 + extra


def check(data):
    require(
        data["plan"] == digest(PLAN)
        and data["demand"] == digest(demand.OUT)
        and data["frontier"] == digest(frontier.OUT)
    )
    reference = frontier.load()["months"]
    require(tuple(data["months"]) == tuple(reference))
    for month, r in data["months"].items():
        old = reference[month]
        require(
            set(r) == {"items", "groups", "second"} and r["second"] == old["second"]
        )
        for k, key in (("items", "first"), ("groups", "ideal_0")):
            require(tuple(r[k]) == SCENES)
            for seq in r[k].values():
                require(
                    len(seq) == N
                    and all(type(f) is int and f >= 0 for f in seq)
                    and sum(seq) == old[key]
                )
            for i in range(N):
                require(sum(r[k]["initial"][:i]) <= sum(r[k]["prior_view"][:i]))
        for s in SCENES:
            require(
                all(a >= b for a, b in zip(r["items"][s], r["groups"][s], strict=True))
            )
    base = demand.totals(demand.load())
    f = frontier.costs(base, demand.totals(frontier.load()), 0, 1, True)
    require((f["known"], f["cancel"]) == (310525, 2556))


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
        require(data == build(args.cosmetics))
    row = totals(data)
    for k in row:
        for s in SCENES:
            print(k, s, [charges(row, h, e, k, s) for h in (12, 24) for e in (0, 1)])


if __name__ == "__main__":
    main()
