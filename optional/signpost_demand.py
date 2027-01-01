"""Potential discovery via pre-enrollment views, never post-enrollment visits."""

import argparse
import csv
import gzip
import json
from collections import defaultdict
from pathlib import Path

from tools.sale_times import require, unique

from . import booth_demand as booth
from .fold import digest

stow = booth.stow
OUT = booth.OUT.with_name("signpost-demand.json")
PLAN = booth.PLAN.with_name("signpost-demand-plan.ko.md")
PIN = "53f6953baec74c53a4968a08511e467adcb4dbcda93c92833653ca4ce0bcdae8"
SCOPES = ("item", "category", "store", "shared_item", "shared_category")
DAYS = tuple(str(i) for i in range(1, 11))
REACH = ("buyers", "pairs", "products", "first", "second")
FIELDS = (
    *REACH,
    "partial",
    "register",
    "seller",
    "normal_learn",
    "normal_poll",
    "rank",
    "sieve",
)


def placements(people, daily, product_categories, latest):
    """Keep no owner key in the output. Never use a category suffix as an identity."""
    result = []
    for owner, visits in people.items():
        enrolled = stow.enroll({owner: visits}, daily)
        if not enrolled:
            continue
        # Eligible products are a subset of this person's views.
        store = max((bits & 1023).bit_length() for bits in visits.values())
        group = []
        for item, cap in enrolled[0]:
            last = visits[item].bit_length()
            category = product_categories[owner].get(item)
            other = latest[owner].get(category, 0) if category else 0
            require(1 <= last <= store <= 10 and other <= store)
            group.append((item, cap, (last, max(last, other), store)))
        result.append(group)
    return result


def observations(records):
    daily = [{} for _ in range(10)]
    slots = [{} for _ in range(stow.anchor.N)]
    people = defaultdict(dict)
    selected = {}
    categories = defaultdict(dict)
    latest = defaultdict(dict)
    for stamp, event, sku, category, _, _, value, identity, _ in records:
        day = int(stamp[8:10])
        if day > 27 or event != "view" and not (day <= 10 and event == "purchase"):
            continue
        item = int(sku)
        if day <= 10:
            owner = int(identity)
            if owner not in selected:
                selected[owner] = (
                    stow.source.lead.pool.assignment("counter-participation", owner)[0]
                    < 10
                )
            if selected[owner]:
                visits = people[owner]
                visits[item] = visits.get(item, 0) | (
                    1024 if event == "purchase" else 1 << (day - 1)
                )
                if event == "view":
                    code = (
                        category if category.isdecimal() and int(category) > 0 else None
                    )
                    prior = categories[owner]
                    if item not in prior or prior[item] != code:
                        prior[item] = code if item not in prior else None
                    if code:
                        most = latest[owner]
                        most[code] = max(day, most.get(code, 0))
        if event == "view":
            table = (
                daily[day - 1]
                if day <= 10
                else slots[(day - 11) * 4 + int(stamp[11:13]) // 6]
            )
            stow.source.merge(table, item, stow.source.lead.pool.cents(value))
    return placements(people, daily, categories, latest), daily, slots


def selected(grouped, index, start):
    require(
        type(index) is int
        and 0 <= index < len(SCOPES)
        and type(start) is int
        and 1 <= start <= 10
    )
    result = []
    partial = 0
    for group in grouped:
        if index < 3:
            reached = [(i, c) for i, c, days in group if days[index] >= start]
        else:
            if not any(days[index - 3] >= start for _, _, days in group):
                continue
            reached = [(i, c) for i, c, _ in group]
        if reached:
            partial += len(reached) < len(group)
            result.append(reached)
    return result, partial


def tally(grouped, daily, slots, free):
    rows = {}
    initial = None
    for index, scope in enumerate(SCOPES):
        rows[scope] = {}
        for day in DAYS:
            if day == "1" and initial is not None:
                rows[scope][day] = initial.copy()
                continue
            cohorts, partial = selected(grouped, index, int(day))
            measured = booth.tally(cohorts, daily, slots, free)
            measured["partial"] = partial
            cell = {k: measured.get(k, 0) for k in FIELDS}
            if day == "1":
                initial = cell
            rows[scope][day] = cell
    return rows


def monthly(root, month):
    archive = root / (month + ".csv.gz")
    require(digest(archive) == stow.source.lead.board.MONTHS[month])
    with gzip.open(archive, "rt", newline="") as stream:
        records = csv.reader(stream)
        require(next(records) == stow.source.lead.pool.HEADER.split(","))
        grouped, daily, slots = observations(records)
    free = {
        i
        for group in grouped
        for i, _, _ in group
        if stow.source.lead.pool.assignment("unsignalled-products", i)[0] < 5
    }
    rows = tally(grouped, daily, slots, free)
    print(month, [rows[s]["10"]["pairs"] for s in SCOPES], flush=True)
    return rows


def sources():
    return {
        p.name: digest(p)
        for p in (PLAN, booth.OUT, Path(booth.__file__), Path(stow.__file__))
    }


def build(root):
    return {
        "sources": sources(),
        "months": {m: monthly(root, m) for m in stow.basis.MONTHS},
    }


def totals(data):
    return {
        s: {
            d: {
                k: sum(month[s][d][k] for month in data["months"].values())
                for k in FIELDS
            }
            for d in DAYS
        }
        for s in SCOPES
    }


def costs(row, calls=1, profile=True, known=False, separate=False):
    require(
        type(calls) is int
        and calls in (1, 3)
        and all(type(f) is bool for f in (profile, known, separate))
    )
    common = row["register"] + calls * row["first"]
    learn = 0 if known else calls * row["normal_learn"]
    extra = (row["buyers"] if profile else 0) + (row["pairs"] if separate else 0)
    return {
        "poll": common + row["normal_poll"] + learn,
        "rank": common + row["rank"] + learn,
        "sieve": common + row["sieve"] + calls * row["seller"] + extra,
        "extra": extra,
    }


def check(data):
    require(set(data) == {"sources", "months"} and data["sources"] == sources())
    require(tuple(data["months"]) == stow.basis.MONTHS)
    bases = booth.load()["months"]
    for month, table in data["months"].items():
        require(tuple(table) == SCOPES)
        for scope in SCOPES:
            require(tuple(table[scope]) == DAYS)
            prior = None
            for day, row in table[scope].items():
                require(
                    set(row) == set(FIELDS)
                    and all(type(v) is int and v >= 0 for v in row.values())
                )
                require(
                    row["partial"] <= row["buyers"] <= row["register"] <= row["pairs"]
                )
                require(
                    row["second"] <= row["first"] <= row["pairs"]
                    and row["products"] <= row["pairs"]
                )
                if day == "1":
                    require(row == {k: bases[month].get(k, 0) for k in FIELDS})
                    for calls in (1, 3):
                        reference = booth.costs(bases[month], calls)
                        require(
                            all(
                                reference[k] == v
                                for k, v in costs(row, calls, profile=False).items()
                                if k != "extra"
                            )
                        )
                if scope in ("store", "shared_item", "shared_category"):
                    require(row["partial"] == 0)
                if prior is not None:
                    require(all(prior[k] >= row[k] for k in FIELDS if k != "partial"))
                prior = row
        for day in DAYS:
            for narrow, broad in (
                ("item", "category"),
                ("category", "store"),
                ("item", "shared_item"),
                ("category", "shared_category"),
                ("shared_item", "shared_category"),
                ("shared_category", "store"),
            ):
                require(
                    all(
                        table[narrow][day][k] <= table[broad][day][k]
                        for k in FIELDS
                        if k != "partial"
                    )
                )
                if broad == "shared_" + narrow:
                    require(table[narrow][day]["buyers"] == table[broad][day]["buyers"])


def load():
    require(digest(OUT) == PIN)
    data = json.loads(OUT.read_text(), object_pairs_hook=unique)
    check(data)
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cosmetics", type=Path)
    args = parser.parse_args()
    data = load()
    if args.cosmetics:
        require(data == build(args.cosmetics))
    table = totals(data)
    for day in DAYS:
        for scope in SCOPES:
            row = table[scope][day]
            print(day, scope, *(row[k] for k in REACH), costs(row))


if __name__ == "__main__":
    main()
