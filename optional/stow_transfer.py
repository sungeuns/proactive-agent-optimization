"""Electronics replay. Only window-level counts survive an invocation."""

import argparse
import csv
import gzip
import hashlib
import json
from collections import Counter, defaultdict
from datetime import timedelta
from pathlib import Path

from tools.sale_times import require, unique

from . import basis_demand as basis
from . import pool_interest as pool
from . import rebound_anchor as anchor
from . import unsignalled_history as source
from .fold import digest

OUT = pool.REPORT.with_name("stow-transfer.json")
PLAN = OUT.parents[1] / "research/stow-transfer-plan.ko.md"
PIN = "c338637cd17532b3cbd6edc7bb9b8d2ec1c683e5475b8c7b07570f437e72d25b"
REL, SHA, START, END = pool.SOURCES["electronics"]
WINDOWS = pool.data_windows(START, END)
TICKS = source.N
SCENARIOS = ("observed", "markdown")
RATES = (10, 100)
POLICIES = tuple(name + str(k) for name in ("plain", "drop", "five") for k in (1, 2))


def panels(path):
    with path.open("rb") as f:
        require(hashlib.file_digest(f, "sha256").hexdigest() == SHA)
    lookup = {
        (first + timedelta(days=d)).isoformat(): (first.isoformat(), d)
        for first in WINDOWS
        for d in range(27)
    }
    result = {
        first.isoformat(): (
            defaultdict(dict),
            [{} for _ in range(10)],
            [{} for _ in range(TICKS)],
        )
        for first in WINDOWS
    }
    used = Counter()
    with gzip.open(path, "rt", newline="") as stream:
        reader = csv.reader(stream)
        require(next(reader) == pool.HEADER.split(","))
        for stamp, event, product, _, _, _, price, owner, _ in reader:
            used["rows"] += 1
            if stamp[:10] not in lookup:
                continue
            used["included"] += 1
            first, d = lookup[stamp[:10]]
            people, daily, slots = result[first]
            sku = int(product)
            if d < 10 and event in ("view", "purchase"):
                series = people[int(owner)]
                series[sku] = series.get(sku, 0) | (
                    1024 if event == "purchase" else 1 << d
                )
            if event == "view":
                row = (
                    daily[d] if d < 10 else slots[(d - 10) * 4 + int(stamp[11:13]) // 6]
                )
                source.merge(row, sku, pool.cents(price))
    return result, dict(used)


def enroll(people, daily):
    subscriptions = []
    for owner, items in people.items():
        sample = pool.assignment("counter-participation", owner)[0]
        watches = []
        for sku, bits in items.items():
            if bits >= 1024 or bits.bit_count() < 2:
                continue
            base = daily[bits.bit_length() - 1][sku]
            cap = source.amount(base, 0) * 95 // 100
            if base and not 0 < source.amount(daily[9].get(sku, 0), 0) <= cap:
                watches.append((sku, cap, base))
        if watches:
            subscriptions.append((sample, watches))
    return subscriptions


def adjust(slots):
    return [
        {
            sku: (price * 90 // 100 if t // 28 == 1 else price)
            for sku, price in row.items()
        }
        for t, row in enumerate(slots)
    ]


def schedules(ledger, high):
    prior = []
    sent = {name: set() for name in POLICIES}
    for tick, _, _, total, *_ in ledger:
        n = sum(v <= total for v in prior)
        prior.append(total)
        for name, ok in (
            ("plain", True),
            ("drop", total < high),
            ("five", total * 100 <= 95 * high),
        ):
            if ok and n < 2:
                sent[name + "2"].add(tick)
                if n == 0:
                    sent[name + "1"].add(tick)
    return sent


def score(cohort, slots, refs, free, original):
    rows = [(0, 0, i, cap) for items in cohort for i, cap, _ in items]
    items = {r[2] for r in rows}
    books = {}
    records = {
        name: Counter(posts=0, attempts=0, bundles=0, first=0, second=0, recovered=0)
        for name in POLICIES
    }
    for sku in items:
        ledger = basis.announcements(slots, sku, sku in free, 0, 1)
        plans = schedules(ledger, refs[sku][0])
        books[sku] = ledger, plans
        for name, when in plans.items():
            records[name]["posts"] += len(when)
    stats = Counter(
        users=len(cohort),
        pairs=len(rows),
        products=len(items),
        raw_drop=0,
        eligible=0,
        again=0,
        visible=0,
        reads=0,
        read_bundles=0,
        learn=0,
    )
    for watches in cohort:
        times = {name: set() for name in POLICIES}
        longest = 0
        for sku, cap, base in watches:
            ledger, plans = books[sku]
            due = [t for t, _, _, v, *_ in ledger if v <= cap]
            end = due[0] + 1 if due else len(slots)
            stats["reads"] += end
            longest = max(longest, end)
            stats["visible"] += int(bool(ledger))
            stats["raw_drop"] += int(
                any(0 < r.get(sku, 0) * 100 <= 95 * base for r in original)
            )
            stats["eligible"] += int(bool(due))
            stats["again"] += int(len(due) > 1)
            for name, when in plans.items():
                rec = records[name]
                times[name].update(when)
                rec["attempts"] += len(when)
                rec["first"] += int(bool(due) and due[0] in when)
                rec["second"] += int(len(due) > 1 and due[1] in when)
                rec["recovered"] += int(bool(when.intersection(due[1:])))
        stats["read_bundles"] += longest
        for name, ticks in times.items():
            records[name]["bundles"] += len(ticks)
    direct = basis.simulate(rows, slots, free, True, 1)["counts"]
    require(direct["hits"] == stats["eligible"] and direct["reads"] == stats["reads"])
    stats["learn"] = direct["learn"]
    return {"counts": dict(stats), "methods": records}


def window(panel):
    people, daily, slots = panel
    participants = enroll(people, daily)
    catalog = {sku for prices in daily for sku in prices}
    refs = anchor.anchors(daily, catalog)
    free = {
        sku for sku in catalog if pool.assignment("unsignalled-products", sku)[0] < 5
    }
    result = {}
    for name, current in zip(SCENARIOS, (slots, adjust(slots)), strict=True):
        active = {}
        for tick, prices in enumerate(current):
            for sku, p in prices.items():
                if p and sku in catalog:
                    basis.add_mask(active, (sku, p < 2000), tick)
        prep = basis.costs(active, free)["1"][1]
        result[name] = {"prep": prep}
        for rate in RATES:
            cohort = [w for draw, w in participants if draw < rate]
            result[name][str(rate)] = score(cohort, current, refs, free, slots)
    return result


def build(path):
    groups, counts = panels(path)
    return {
        "source": pool.BASE + REL,
        "sha256": SHA,
        "plan": digest(PLAN),
        "data": counts,
        "windows": {start: window(group) for start, group in groups.items()},
    }


def totals(data, name, rate):
    counts = Counter()
    records = {m: Counter() for m in POLICIES}
    for win in data["windows"].values():
        record = win[name][str(rate)]
        counts.update(record["counts"])
        counts["prep"] += win[name]["prep"]
        for m in POLICIES:
            records[m].update(record["methods"][m])
    return counts, records


def costs(stats, records, setup, batch):
    initial = {"cart": 3 * stats["pairs"], "owner": stats["users"], "prior": 0}[setup]
    cold = initial + 3 * stats["eligible"]
    result = {
        "poll": cold + stats["read_bundles" if batch else "reads"] + 3 * stats["learn"]
    }
    for method, r in records.items():
        result[method] = (
            cold + r["bundles" if batch else "attempts"] + 3 * stats["prep"]
        )
    return result


def overhead(cost, multiple):
    """Additional common request budget. Negative means already short."""
    return (cost["poll"] - multiple * cost["drop2"]) // (multiple - 1)


def check(data):
    require(
        data["source"] == pool.BASE + REL
        and data["sha256"] == SHA
        and data["plan"] == digest(PLAN)
    )
    require(data["data"] == {"rows": 885129, "included": 754430})
    require(set(data["windows"]) == {w.isoformat() for w in WINDOWS})
    for block in data["windows"].values():
        for name in SCENARIOS:
            group = block[name]
            require(type(group["prep"]) is int and 0 <= group["prep"] <= 12)
            for rate in RATES:
                row = group[str(rate)]
                c = row["counts"]
                require(all(type(v) is int and v >= 0 for v in c.values()))
                require(0 < c["users"] <= c["pairs"])
                require(
                    c["users"] <= c["read_bundles"] <= c["reads"] <= c["pairs"] * TICKS
                )
                require(c["read_bundles"] <= c["users"] * TICKS)
                require(c["again"] <= c["eligible"] <= c["visible"] <= c["pairs"])
                require(c["learn"] <= c["reads"] and c["raw_drop"] <= c["visible"])
                require(c["products"] <= c["pairs"])
                require(
                    c["reads"] >= (c["pairs"] - c["eligible"]) * TICKS + c["eligible"]
                )
                for k in ("pairs", "users", "raw_drop", "products"):
                    require(c[k] == block["observed"][str(rate)]["counts"][k])
                methods = row["methods"]
                require(set(methods) == set(POLICIES))
                for key, m in methods.items():
                    require(all(type(v) is int and v >= 0 for v in m.values()))
                    require(m["first"] == c["eligible"])
                    require(m["second"] <= m["recovered"] <= c["again"])
                    if key.endswith("2"):
                        require(m["second"] == c["again"])
                    require(
                        m["first"] + m["second"] <= m["attempts"] <= c["pairs"] * TICKS
                    )
                    require(m["posts"] <= min(m["attempts"], c["products"] * TICKS))
                    require(m["bundles"] <= min(m["attempts"], c["users"] * TICKS))
                for field in ("posts", "attempts", "bundles"):
                    for rank in ("1", "2"):
                        require(
                            methods["five" + rank][field]
                            <= methods["drop" + rank][field]
                            <= methods["plain" + rank][field]
                        )
                    for k in ("plain", "drop", "five"):
                        require(methods[k + "1"][field] <= methods[k + "2"][field])
    return data


def load():
    require(digest(OUT) == PIN)
    return check(json.loads(OUT.read_bytes(), object_pairs_hook=unique))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--electronics",
        type=Path,
        help="Path to the original REES46 electronics-events.csv.gz archive",
    )
    args = parser.parse_args()
    data = load()
    if args.electronics:
        require(build(args.electronics) == data)
    for scenario in SCENARIOS:
        for rate in RATES:
            c, r = totals(data, scenario, rate)
            print(scenario, rate, c["pairs"], c["eligible"], c["again"])
            for setup in ("cart", "owner", "prior"):
                req = costs(c, r, setup, True)
                print(setup, req["poll"], req["drop2"], overhead(req, 100))


if __name__ == "__main__":
    main()
