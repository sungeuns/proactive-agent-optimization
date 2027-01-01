"""Daily group event replay. Counts are price observations, not deliveries to customers."""

import argparse
import csv
import hashlib
import json
from collections import Counter
from decimal import Decimal

from tools.sale_times import require, unique

from . import mend_anchor as prior

mend = prior.mend
groups = prior.prior
base = groups.base
OUT = prior.OUT.with_name("carry-prices.json")
PIN = "91bef6e99689d7af95947298bd69a8b19c16b69fc14c6a8e4becbd7d7f68f353"
PRIMARY = "19f14593e4eaac04aecc7aea37d7597a87baec05be962c91aee222a77f2217bf"
ORIGINAL = base.panel.prior.PINS
ADDITIONAL = {
    "2025-01": "beaf17901b2d6ce371d242701e780606bdae1700aeb9e96a859b02d599deb348",
    "2026-07": "2904d24f5b113751cf2dc58995e52779f137f4d9f4a65639acd1ec98ddfc15f5",
}
SOURCES = {**ORIGINAL, **ADDITIONAL}
ALL = base.FULL
SCENARIOS = ("now", "lost", "outage", "next", "both")
LATE = ("next", "both")
ADDED = ("piggy", "carry", "once", "twice")
PAYLOADS = ("rows", "group", "echo", *ADDED)
POLICIES = ("anchor2", "signal2", *PAYLOADS)
FIELDS = (
    "sent",
    "rows",
    "lost",
    "outside",
    "reads",
    "readRows",
    "first",
    "episode",
    "ever",
)
OUTAGE = groups.bits([6, 7, 8])


def load(month):
    """Mirror the original day-one catalog; no need to retain days 2 to 14."""
    path = base.panel.prior.SOURCES / f"pricecatcher_{month}.csv"
    with path.open("rb") as f:
        require(hashlib.file_digest(f, "sha256").hexdigest() == SOURCES[month])
    data = {day: {} for day in (1, *range(15, 30))}
    with path.open(encoding="utf-8-sig", newline="") as f:
        lines = csv.reader(f, strict=True)
        require(next(lines) == ["date", "premise_code", "item_code", "price"])
        for date, store, product, price in lines:
            require(date[:7] == month)
            day = int(date[8:])
            if day not in data:
                continue
            key = int(store), int(product)
            if day != 1 and key not in data[1]:
                continue
            cents = Decimal(price) * 100
            require(key not in data[day] and cents == int(cents) > 0)
            data[day][key] = int(cents)
    require(bool(data[1]) and bool(data[15]))
    catalog = dict(enumerate(sorted(data[1]), 1))
    aliases = {k: i for i, k in catalog.items()}
    return catalog, [{aliases[k]: v for k, v in data[d].items()} for d in range(15, 30)]


def union(rows):
    mask = 0
    for r in rows:
        mask |= r
    return mask


def observe(initial, readings):
    lower, missing, _ = base.series(initial, readings)
    drop = mend.signals(initial, readings)
    first = lower & -lower
    require(first & drop == first)
    return first, base.first_run(lower), lower, ALL ^ missing, drop


def plans(events):
    """The common storefront sees the five price series, no private thresholds."""
    present = [e[3] for e in events]
    drops = [e[4] for e in events]
    sent = union(drops)
    echo = (sent | sent << 1) & union(present)
    first = [e[0] for e in events]

    def also_yesterday(rows):
        return [(r | r << 1) & p for r, p in zip(rows, present, strict=True)]

    carry = also_yesterday(drops)
    twice = also_yesterday(first)
    piggy = [
        (d | d << 1 | d << 2) & p & sent for d, p in zip(drops, present, strict=True)
    ]
    return {
        "piggy": (sent, piggy),
        "carry": (union(carry), carry),
        "once": (union(first), first),
        "twice": (union(twice), twice),
        "anchor2": (union(first), ()),
        "signal2": (sent, ()),
        "rows": (sent, drops),
        "group": (sent, [s & sent for s in present]),
        "echo": (echo, [s & echo for s in present]),
    }


def fresh_reads(events, hints, budget):
    """A one-day-old price is only a prompt. Reread all five, including other drops."""
    pending = [
        (row[2], (row[2] & mask) << 1 & ALL)
        for row, mask in zip(events, hints, strict=True)
    ]
    reads = 0
    while pending and reads.bit_count() < budget:
        todo = union(signal for _, signal in pending)
        if not todo:
            break
        bit = todo & -todo
        reads |= bit
        pending = [
            (low, signal ^ (signal & bit)) for low, signal in pending if not low & bit
        ]
    return reads


def evaluate(events, row, policy, sent, prices, lost, delay, cap=2):
    received = sent & ~lost
    scheduled = received << delay
    if not prices:
        require(policy in ("anchor2", "signal2"))
        reads = mend.respond(scheduled, 2)
        seen = [reads] * len(events)
    elif delay:
        hints = [p & received for p in prices]
        reads = fresh_reads(events, hints, cap)
        seen = [reads] * len(events)
    else:
        reads = 0
        seen = [p & received for p in prices]
    row[0] += sent.bit_count()
    row[1] += sum(p.bit_count() for p in prices)
    row[2] += (sent & lost).bit_count()
    row[3] += (scheduled >> 14).bit_count()
    row[4] += reads.bit_count()
    for mask, (first, episode, lower, present, _) in zip(seen, events, strict=True):
        row[5] += (present & reads).bit_count()
        row[6] += bool(first & mask)
        row[7] += bool(episode & mask)
        row[8] += bool(lower & mask)


def best_common(histories):
    """One vector of monthly maxima over all 16,384 calendars, by cardinality."""
    weights = Counter()
    for mask, count in histories.items():
        weights[base.first_run(mask)] += count
    best = [0] * 15
    for m, score in enumerate(base.coverage(weights)):
        n = m.bit_count()
        best[n] = max(best[n], score)
    return {str(i): v for i, v in enumerate(best)}


def mixed(n, cost, best):
    checks, extra = divmod(min(cost, 14 * n), n)
    total = best[str(checks)] * (n - extra)
    if extra:
        total += best[str(checks + 1)] * extra
    return (total * 1000 + n // 2) // n


def measure(month, catalog, days):
    histories = Counter()
    table = {mode: {key: [0] * len(FIELDS) for key in POLICIES} for mode in SCENARIOS}
    for mode in LATE:
        table[mode].update({k + "Any": [0] * len(FIELDS) for k in PAYLOADS})
    n = 0
    observed = 0
    for batch in groups.assign(month, catalog, days[0]):
        n += 1
        events = []
        for key, _ in batch:
            entry = observe(days[0][key], [d.get(key) for d in days[1:]])
            histories[entry[2]] += 1
            observed += entry[3].bit_count()
            events.append(entry)
        packages = plans(events)
        lost = prior.losses(month, catalog[batch[0][0]], 15, packages["echo"][0])
        for mode, missing, delay in (
            ("now", 0, 0),
            ("lost", lost, 0),
            ("outage", OUTAGE, 0),
            ("next", 0, 1),
            ("both", lost, 1),
        ):
            for key, (sent, prices) in packages.items():
                evaluate(events, table[mode][key], key, sent, prices, missing, delay)
                if delay and prices:
                    evaluate(
                        events,
                        table[mode][key + "Any"],
                        key,
                        sent,
                        prices,
                        missing,
                        delay,
                        14,
                    )
    best = best_common(histories)
    scores = {}
    for mode, policies in table.items():
        scores[mode] = {}
        for name, row in policies.items():
            d = dict(zip(FIELDS, row, strict=True))
            d["sameCostMilli"] = mixed(n, d["sent"] + d["reads"], best)
            scores[mode][name] = d
    return {
        "groups": n,
        "registered": 5 * n,
        "excluded": len(days[0]) - 5 * n,
        "eligible": 5 * n - histories[0],
        "dailyReads": 14 * n,
        "dailyRows": observed,
        "oneDay": sum(
            f for mask, f in histories.items() if base.first_run(mask).bit_count() == 1
        ),
        "best": best,
        "scores": scores,
    }


def verify(data):
    raw = prior.OUT.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == prior.PIN == data["prior"])
    refs = json.loads(raw)["months"]
    require(data["sources"] == SOURCES and set(data["months"]) == set(SOURCES))
    require(data["fields"] == list(FIELDS))
    for name, months in (("original", ORIGINAL), ("additional", ADDITIONAL)):
        require(data[name] == base.totals({m: data["months"][m] for m in months}))
    for month, cohort in data["months"].items():
        n = cohort["groups"]
        total = cohort["eligible"]
        best = cohort["best"]
        require(cohort["registered"] == 5 * n and cohort["dailyReads"] == 14 * n)
        require(
            cohort["oneDay"] <= total <= 5 * n
            and total <= cohort["dailyRows"] <= 70 * n
        )
        require(best["0"] == 0 and best["14"] == total)
        require(all(best[str(i)] <= best[str(i + 1)] for i in range(14)))
        table = cohort["scores"]
        require(set(table) == set(SCENARIOS))
        for mode, rows in table.items():
            expected = set(POLICIES)
            if mode in LATE:
                expected.update(k + "Any" for k in PAYLOADS)
            require(set(rows) == expected)
            for name, x in rows.items():
                require(set(x) == set(FIELDS) | {"sameCostMilli"})
                require(0 <= x["first"] <= x["episode"] <= x["ever"] <= total)
                require(0 <= x["lost"] + x["outside"] <= x["sent"] <= 14 * n)
                require(0 <= x["rows"] <= x["sent"] * 5)
                require(0 <= x["readRows"] <= x["reads"] * 5)
                require(x["sameCostMilli"] == mixed(n, x["sent"] + x["reads"], best))
                base_name = name.removesuffix("Any")
                require(x["sent"] == table["now"][base_name]["sent"])
                require(x["rows"] == table["now"][base_name]["rows"])
                if base_name not in PAYLOADS:
                    require(x["reads"] == 2 * n and x["rows"] == 0)
                elif mode not in LATE:
                    require(x["reads"] == 0 and x["outside"] == 0)
                else:
                    require(x["first"] == 0 or x["reads"] > 0)
                    require(x["reads"] <= x["sent"] - x["lost"] - x["outside"])
                    require(name.endswith("Any") or x["reads"] <= 2 * n)
            require(
                rows["signal2"]["sent"]
                == rows["rows"]["sent"]
                == rows["group"]["sent"]
                <= rows["echo"]["sent"]
            )
            require(
                rows["rows"]["rows"] <= rows["group"]["rows"] <= rows["echo"]["rows"]
            )
            if mode not in LATE:
                for key in ("first", "episode", "ever"):
                    require(
                        rows["rows"][key] <= rows["group"][key] <= rows["echo"][key]
                    )
            if month in ORIGINAL and mode != "outage":
                ref = refs[month]["15"]
                require(n == ref["groups"] and total == ref["eligible"])
                x = rows["anchor2"]
                require(x["sent"] == ref["offsets"]["0"]["signals"])
                require(x["sameCostMilli"] == ref["offsets"]["0"]["sameCostMilli"])
                for key in ("first", "episode", "ever"):
                    require(
                        x[key]
                        == ref["offsets"]["0"]["scores"][
                            "loss" if mode == "lost" else mode
                        ][key]
                    )
            require(rows["piggy"]["sent"] == rows["rows"]["sent"])
            require(rows["once"]["sent"] == rows["anchor2"]["sent"])
            require(rows["once"]["rows"] == total)
            require(
                rows["twice"]["rows"] <= rows["carry"]["rows"] <= rows["echo"]["rows"]
            )
            require(
                rows["rows"]["rows"] <= rows["piggy"]["rows"] <= rows["group"]["rows"]
            )
            if mode not in LATE:
                for key in ("first", "episode", "ever"):
                    require(
                        rows["once"][key]
                        <= rows["twice"][key]
                        <= rows["carry"][key]
                        <= rows["echo"][key]
                    )
                    require(
                        rows["rows"][key] <= rows["piggy"][key] <= rows["group"][key]
                    )
        for key in PAYLOADS:
            require(table["now"][key]["first"] == total)
    primary = json.loads(json.dumps(data))
    for cohort in (
        primary["original"],
        primary["additional"],
        *primary["months"].values(),
    ):
        for table in cohort["scores"].values():
            for key in ADDED:
                del table[key]
                table.pop(key + "Any", None)
    require(
        hashlib.sha256(
            (json.dumps(primary, indent=2, sort_keys=True) + "\n").encode()
        ).hexdigest()
        == PRIMARY
    )
    return data


def build():
    months = {}
    for m in SOURCES:
        catalog, days = load(m)
        months[m] = measure(m, catalog, days)
        print(m, months[m]["groups"], months[m]["eligible"], flush=True)
        del catalog, days
    return verify(
        {
            "sources": SOURCES,
            "prior": prior.PIN,
            "fields": list(FIELDS),
            "months": months,
            "original": base.totals({m: months[m] for m in ORIGINAL}),
            "additional": base.totals({m: months[m] for m in ADDITIONAL}),
        }
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    flags = parser.add_mutually_exclusive_group()
    flags.add_argument("--record", action="store_true")
    flags.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.record:
        OUT.write_text(json.dumps(build(), indent=2, sort_keys=True) + "\n")
    raw = OUT.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if not args.record:
        require(digest == PIN)
    data = verify(json.loads(raw, object_pairs_hook=unique))
    if args.replay:
        require(data == build())
    print("Carry prices", digest, data["additional"]["eligible"])


if __name__ == "__main__":
    main()
