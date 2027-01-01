"""Replay explicit public price-drop contracts. Only aggregate cells are persisted."""

import argparse
import csv
import gzip
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

from tools.sale_times import require, unique

from . import basis_demand as h
from . import rebound_history as old
from . import unsignalled_history as source
from .fold import digest

OUT = old.OUT.with_name("rebound-anchor.json")
PLAN = old.PLAN.with_name("rebound-anchor-plan.ko.md")
PIN = "f92dd28ae7b99a163dc31bfe20ceb32db3682228adba43352ea44fa00a6c2c33"
N = old.N
METHODS = ("all", "two", "drop", "five", "last", "all_drop", "all_five")


# Mirrors counter_history.load, retaining the first ten item-day maps in RAM.
def read_source(root, month):
    path = root / (month + ".csv.gz")
    with path.open("rb") as stream:
        require(
            hashlib.file_digest(stream, "sha256").hexdigest()
            == source.lead.board.MONTHS[month]
        )
    people = defaultdict(dict)
    daily = [{} for _ in range(10)]
    slots = [{} for _ in range(N)]
    initial = Counter()
    with gzip.open(path, "rt", newline="") as f:
        rows = csv.reader(f)
        require(next(rows) == source.lead.pool.HEADER.split(","))
        for stamp, event, sku, _, _, _, value, owner, _ in rows:
            day = int(stamp[8:10])
            if day > 27 or event != "view" and not (day <= 10 and event == "purchase"):
                continue
            item = int(sku)
            if day <= 10:
                bucket = people[int(owner)]
                bucket[item] = bucket.get(item, 0) | (
                    1024 if event == "purchase" else 1 << (day - 1)
                )
            if event == "view":
                price = source.lead.pool.cents(value)
                if day <= 10:
                    source.merge(daily[day - 1], item, price)
                    initial[item] += 1
                else:
                    t = (day - 11) * 4 + int(stamp[11:13]) // 6
                    source.merge(slots[t], item, price)
    enrollments = []
    for owner, items in people.items():
        draw = source.lead.pool.assignment("counter-participation", owner)[0]
        phase = source.lead.pool.assignment("unsignalled", owner)[1] % 4
        for item, bits in items.items():
            if bits >= 1024 or bits.bit_count() < 2:
                continue
            base = daily[bits.bit_length() - 1][item]
            cap = source.amount(base, 0) * 95 // 100
            if base and not 0 < source.amount(daily[9].get(item, 0), 0) <= cap:
                enrollments.append((draw, phase, item, cap))
    return daily, initial, enrollments, slots


def anchors(daily, items):
    result = {}
    for item in items:
        amounts = [source.amount(row[item], 0) for row in daily if row.get(item, 0) > 0]
        if amounts:
            result[item] = (max(amounts), amounts[-1], len(amounts))
    return result


def publish(ledger, high, last):
    limits = {
        "all": None,
        "two": None,
        "drop": high - 1,
        "five": high * 95 // 100,
        "last": last - 1,
        "all_drop": high - 1,
        "all_five": high * 95 // 100,
    }
    return {
        k: (
            bound,
            {
                t
                for t, x, r in ledger
                if (k.startswith("all") or r <= 2) and (bound is None or x <= bound)
            },
        )
        for k, bound in limits.items()
    }


def audit(cell, due, cap, bound, sent):
    seen = sent.intersection(due)
    cell["outside"] += int(bound is not None and cap > bound)
    cell["attempts"] += len(sent)
    cell["first"] += int(bool(due) and due[0] in seen)
    cell["second"] += int(len(due) >= 2 and due[1] in seen)
    cell["both"] += int(len(due) >= 2 and due[0] in seen and due[1] in seen)
    cell["ever"] += int(bool(seen))
    cell["later"] += int(bool(sent.intersection(due[1:])))


def monthly(root, month):
    daily, initial, rows, slots = read_source(root, month)
    refs = anchors(daily, initial)
    free = {
        item
        for item in initial
        if source.lead.pool.assignment("unsignalled-products", item)[0] < 5
    }
    cohort = [(phase, item, cap) for draw, phase, item, cap in rows if draw < 10]
    active = {i for _, i, _ in cohort}
    data = {
        "catalog": {
            "items": len(initial),
            "valid": len(refs),
            "days": sum(v[2] for v in refs.values()),
            "active": len(active),
            "active_days": sum(refs[i][2] for i in active),
            "changed": sum(refs[i][0] != refs[i][1] for i in active),
        }
    }
    for mode in old.MODES:
        stride = h.source.SCENARIOS[mode][1]
        policies = {
            k: Counter(
                posts=0,
                attempts=0,
                outside=0,
                first=0,
                second=0,
                both=0,
                ever=0,
                later=0,
            )
            for k in METHODS
        }
        books = {}
        for phase, item, cap in cohort:
            phase %= stride
            key = (item, phase)
            if key not in books:
                observed = h.announcements(slots, item, item in free, phase, stride)
                ledger = list(old.rank((r[0], r[3]) for r in observed))
                plans = publish(ledger, *refs[item][:2])
                books[key] = ledger, plans
                for name, (_, sent) in plans.items():
                    policies[name]["posts"] += len(sent)
            ledger, plans = books[key]
            due = [t for t, x, _ in ledger if x <= cap]
            for name, (bound, sent) in plans.items():
                audit(policies[name], due, cap, bound, sent)
        data[mode] = {
            "pairs": len(cohort),
            "publishers": len(books),
            "policies": policies,
        }
    print(month, data["often"], flush=True)
    return data


def sources():
    return {
        p.name: digest(p)
        for p in (
            PLAN,
            old.OUT,
            h.OUT,
            Path(h.__file__),
            Path(h.source.__file__),
            Path(old.__file__),
            Path(source.__file__),
        )
    }


def build(root):
    return {"sources": sources(), "months": {m: monthly(root, m) for m in old.MONTHS}}


def check(data):
    require(data["sources"] == sources() and tuple(data["months"]) == old.MONTHS)
    prev = old.load()
    for month, row in data["months"].items():
        require(tuple(row) == ("catalog", *old.MODES))
        catalog = row["catalog"]
        require(
            0
            <= catalog["changed"]
            <= catalog["active"]
            <= catalog["valid"]
            <= catalog["items"]
        )
        require(catalog["active"] <= catalog["active_days"] <= 10 * catalog["active"])
        require(catalog["active_days"] <= catalog["days"] <= 10 * catalog["valid"])
        for mode in old.MODES:
            ref = prev["months"][month][mode]
            stats = ref["stats"]
            first = stats["hits"]
            second = first - stats["single"]
            require(
                all(row[mode][key] == stats[key] for key in ("pairs", "publishers"))
            )
            policies = row[mode]["policies"]
            require(tuple(policies) == METHODS)
            for k, cell in policies.items():
                require(0 <= cell["posts"] <= cell["attempts"])
                require(0 <= cell["both"] <= cell["second"] <= cell["later"] <= second)
                require(cell["both"] <= cell["first"] <= cell["ever"] <= first)
                if k != "last":
                    require(
                        cell["outside"] == 0
                        and cell["first"] == first
                        and cell["both"] == second
                    )
                else:
                    require(
                        max(first - cell["first"], second - cell["both"])
                        <= cell["outside"]
                        <= stats["pairs"]
                    )
            for key in ("posts", "attempts"):
                require(policies["two"][key] == ref["depth"]["2"][key])
                require(policies["all"][key] == ref["depth"]["68"][key])
                for small, big in (
                    ("last", "drop"),
                    ("five", "drop"),
                    ("drop", "two"),
                    ("two", "all"),
                    ("drop", "all_drop"),
                    ("five", "all_five"),
                    ("all_five", "all_drop"),
                    ("all_drop", "all"),
                ):
                    require(policies[small][key] <= policies[big][key])


def totals(data, mode):
    row = old.aggregate(data, mode)
    charges = h.compare(h.load(), mode)
    row["direct"] = charges["poll"]
    row["seller_requests"] = charges["seller"]
    for cell in row["policies"].values():
        cell["requests"] = (
            3 * (row["pairs"] + cell["ever"]) + charges["seller"] + cell["attempts"]
        )
        cell["extra_for_tenfold"] = row["direct"] // 10 - cell["requests"]
        cell["requests_if_first_lost"] = cell["requests"] - 3 * (
            cell["ever"] - cell["later"]
        )
    return row


def load():
    require(digest(OUT) == PIN)
    data = json.loads(OUT.read_bytes(), object_pairs_hook=unique)
    check(data)
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cosmetics", type=Path)
    options = parser.parse_args()
    data = load()
    if options.cosmetics:
        require(build(options.cosmetics) == data)
    print("Catalog", old.aggregate(data, "catalog"))
    for mode in old.MODES:
        print(mode, totals(data, mode))
    print("Four months and two cadences verified.")


if __name__ == "__main__":
    main()
