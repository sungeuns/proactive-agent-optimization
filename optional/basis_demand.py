"""Amortization of guest fee checks. Store only monthly aggregate counts."""

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from tools.sale_times import require, unique

from . import counter_history as source

OUT = source.OUT.with_name("basis-demand.json")
PLAN = OUT.parents[1] / "research" / "basis-demand-plan.ko.md"
FOLLOW = PLAN.with_name("basis-demand-follow-plan.ko.md")
MONTHS = source.MONTHS[1:]
MODES = ("one", "ten", "all", "often")
WIDTHS = (1, 8, 64, 512, 0)
EPOCHS = tuple(
    ((1 << b) - 1) ^ ((1 << a) - 1) for a, b in ((0, 28), (28, 56), (56, 68))
)


def add_mask(bins, key, tick):
    bins[key] = bins.get(key, 0) | (1 << tick)


def costs(bins, allowed):
    """Compare lazy/full market snapshots by filtering actual observations; no forward fill."""
    out = {}
    for width in WIDTHS:
        groups = {}
        for (sku, low), mask in bins.items():
            # Maintain separate prices of shipping above and below the threshold,
            # and separate contracts even if their current rates match.
            key = (sku % width if width else sku, low, sku in allowed)
            groups[key] = groups.get(key, 0) | mask
        out[str(width or "item")] = [
            sum(v.bit_count() for v in groups.values()),
            sum(bool(v & epoch) for epoch in EPOCHS for v in groups.values()),
        ]
    return out


def simulate(rows, slots, allowed, waiver, stride):
    demand = Counter()
    stats = Counter(
        pairs=0,
        reads=0,
        hits=0,
        missing=0,
        repeat=0,
        memo=0,
        learn=0,
        candidates=0,
        waived_hits=0,
    )
    bins = {}
    for _, phase, item, cap in rows:
        stats["pairs"] += 1
        demand[item] += 1
        prices, surcharges = set(), set()
        for t in range(phase % stride, len(slots), stride):
            stats["reads"] += 1
            p = slots[t].get(item, 0)
            if not p:
                stats["missing"] += 1
                continue
            epoch = t // 28
            low = p < 2000
            floor = p + (250 if low and not (waiver and epoch == 1) else 0)
            if floor > cap:
                continue
            stats["candidates"] += 1
            add_mask(bins, (item, low), t)
            waived = item in allowed and epoch == 1
            total = p + (250 if low and not waived else 0) + (0 if epoch == 1 else 100)
            if total <= cap:
                stats["hits"] += 1
                stats["waived_hits"] += int(waived and low and p + 250 > cap)
                break
            stats["repeat"] += 1
            prices.add((epoch, p))
            surcharges.add((epoch, low))
        stats["memo"] += len(prices)
        stats["learn"] += len(surcharges)
    stats["products"] = len(demand)
    stats["top"] = sum(n for _, n in demand.most_common((len(demand) + 99) // 100))
    return {"counts": dict(stats), "lazy": costs(bins, allowed)}


def announcements(slots, item, eligible, phase, stride):
    """Emit without a buyer or limit. Each ledger depends on the current prefix only."""
    lowest, ledger = {}, []
    for t in range(phase % stride, len(slots), stride):
        p = slots[t].get(item, 0)
        if not p:
            continue
        epoch, low = t // 28, p < 2000
        delivery = 250 if low and not (eligible and epoch == 1) else 0
        total = p + delivery + (0 if epoch == 1 else 100)
        # Strong private check: never need a higher price at the same fixed extra charge.
        floor = p + (250 if low and epoch != 1 else 0)
        group = (epoch, low)
        flags = []
        for key, value in (("unit", p), (group, p), ("total", total)):
            is_low = key not in lowest or lowest[key] > value
            if is_low:
                lowest[key] = value
            flags.append(is_low)
        ledger.append((t, floor, group, total, *flags))
    return ledger


def notices(rows, slots, allowed, stride):
    selected = {(item, phase % stride) for _, phase, item, _ in rows}
    tables = {
        (item, phase): announcements(slots, item, item in allowed, phase, stride)
        for item, phase in selected
    }
    stats = Counter(
        positive=0,
        unit=0,
        subgroups=0,
        total=0,
        hits=0,
        rejected=0,
        unit_hit=0,
        unit_late=0,
        unit_miss=0,
        ledgers=len(tables),
    )
    for _, phase, item, cap in rows:
        series = tables[item, phase % stride]
        first = None
        seen = set()
        for t, floor, group, value, unit, subgroup, total in series:
            if first is None:
                stats["positive"] += 1
                stats["subgroups"] += subgroup
                stats["total"] += total
                if value <= cap:
                    require(subgroup and total)
                    stats["hits"] += 1
                    first = t
                elif subgroup and floor <= cap:
                    seen.add(group)
            if unit:
                stats["unit"] += 1
                if value <= cap:
                    require(first is not None)
                    stats["unit_hit" if t == first else "unit_late"] += 1
                    break
        else:
            stats["unit_miss"] += int(first is not None)
        stats["rejected"] += len(seen)
    return dict(stats)


def simulate_month(month, data):
    _, initial, rows, slots = data
    available = {}
    for t, slot in enumerate(slots):
        for item, price in slot.items():
            if price and item in initial:
                add_mask(available, (item, price < 2000), t)
    free = {
        item
        for item in initial
        if source.source.lead.pool.assignment("unsignalled-products", item)[0] < 5
    }
    result = {}
    for policy, allowed in (("fee", set()), ("waiver", free)):
        block = {"full": costs(available, allowed)}
        for mode in MODES:
            share, stride, _ = source.SCENARIOS[mode]
            sample = (r for r in rows if r[0] < share)
            block[mode] = simulate(sample, slots, allowed, policy == "waiver", stride)
        result[policy] = block
    result["delivery"] = {
        mode: notices(
            [r for r in rows if r[0] < 10], slots, free, source.SCENARIOS[mode][1]
        )
        for mode in ("ten", "often")
    }
    print("computed", month, flush=True)
    return result


def requests(counts, paid=0, extra=0):
    return counts["reads"] + 3 * (counts["pairs"] + counts["hits"] + paid) + extra


def threshold(counts, multiple, probes=0, extra=0, *, carts_only=False):
    """Minimum failed direct guest carts needed for that cost ratio."""
    if carts_only:
        return (multiple - 1) * counts["hits"] + multiple * probes
    gap = multiple * requests(counts, probes, extra) - requests(counts)
    return (gap + 2) // 3


def aggregate(data, policy, mode):
    counts, values = Counter(), Counter()
    for records in data.values():
        case = records[policy]
        counts.update(case[mode]["counts"])
        for name, costs_ in (("full", case["full"]), ("lazy", case[mode]["lazy"])):
            for width, pair in costs_.items():
                for index, n in enumerate(pair):
                    values[name, width, index] += n
    return counts, values


def messages(data, mode):
    counts = Counter()
    for record in data.values():
        counts.update(record["delivery"][mode])
    return counts


def compare(data, mode, width="1", period=1):
    """Same first qualifying contacts, with the strong counterpart allowed to skip reads."""
    c, prices = aggregate(data, "waiver", mode)
    d = messages(data, mode)
    cost = 3 * (c["pairs"] + c["hits"])
    seller = 3 * prices["full", width, period]
    direct = cost + 3 * c["learn"]
    return {
        "cold": cost,
        "seller": seller,
        "poll": direct + c["reads"],
        "poll_grouped": cost + seller + c["reads"],
        "known_only": direct + d["positive"],
        "records": direct + d["subgroups"],
        "grouped_records": cost + seller + d["total"],
        "tariff_records": cost + d["total"],
    }


def check(data):
    require(set(data) == set(MONTHS))
    original = {
        k: {name: a for name, a in v.items() if name != "delivery"}
        for k, v in data.items()
    }
    stream = json.dumps(original, sort_keys=True, separators=(",", ":")).encode()
    require(
        hashlib.sha256(stream).hexdigest()
        == "f0c14140e656990fb64c73dc4a5b9d4451f8e87fadeffa5d8d05aa08c2238573"
    )
    raw = source.OUT.read_bytes()
    require(
        hashlib.sha256(raw).hexdigest()
        == "b53bb95b695a3b6392064b164917e6f81777994c7c15f6626abcbbacce6da7b6"
    )
    old = json.loads(raw, object_pairs_hook=unique)
    for month, result in data.items():
        require(set(result) == {"fee", "waiver", "delivery"})
        require(set(result["delivery"]) == {"ten", "often"})
        for mode, row in result["delivery"].items():
            c = result["waiver"][mode]["counts"]
            require(all(type(v) is int and v >= 0 for v in row.values()))
            require(row["ledgers"] <= c["pairs"])
            require(
                row["hits"]
                == c["hits"]
                == row["unit_hit"] + row["unit_late"] + row["unit_miss"]
            )
            require(row["rejected"] == c["learn"])
            require(row["positive"] == c["reads"] - c["missing"])
            require(row["hits"] <= row["total"] <= row["subgroups"] <= row["positive"])
        for name, block in original[month].items():
            require(set(block) == {"full", *MODES})
            for mode in MODES:
                c = block[mode]["counts"]
                base = old[month][mode]
                require(all(type(v) is int and v >= 0 for v in c.values()))
                for stat in ("pairs", "products"):
                    require(c[stat] == base["counts"][stat])
                require(c["products"] <= c["pairs"] <= c["reads"])
                require(c["top"] <= c["pairs"])
                require(c["learn"] <= c["memo"] <= c["repeat"])
                require(c["waived_hits"] <= c["hits"] <= c["pairs"])
                require(
                    c["candidates"]
                    == c["hits"] + c["repeat"]
                    <= c["reads"] - c["missing"]
                )
                require(threshold(c, 10) > c["repeat"])
                if name == "fee":
                    for stat in ("reads", "missing", "hits"):
                        require(c[stat] == base["counts"][stat])
                    for col, rule in (("repeat", "shipping"), ("memo", "memo")):
                        require(c[col] == base["methods"][rule]["rejections"])
                    require(not c["waived_hits"])
                else:
                    require(c["reads"] <= base["counts"]["reads"])
                    require(c["hits"] >= base["counts"]["hits"])
                lazy = block[mode]["lazy"]
                require(lazy["item"][0] <= c["candidates"])
                for table in (block["full"], lazy):
                    require(set(table) == {"1", "8", "64", "512", "item"})
                    previous = [0, 0]
                    for k in ("1", "8", "64", "512", "item"):
                        pair = table[k]
                        require(all(type(v) is int for v in pair))
                        require(pair[0] >= pair[1] >= 0)
                        for j in range(2):
                            require(previous[j] <= pair[j] <= block["full"][k][j])
                        previous = pair


def load():
    require(
        hashlib.sha256(PLAN.read_bytes()).hexdigest()
        == "a5664074990422059e4820a46dfe464befa05d2afc336fe8bbde039b172b9924"
    )
    require(
        hashlib.sha256(FOLLOW.read_bytes()).hexdigest()
        == "63ab68f5f18ab9348b508517f0f2a338b1b2f2bb3d5c8aec8f9e163f818b1ce8"
    )
    raw = OUT.read_bytes()
    require(
        hashlib.sha256(raw).hexdigest()
        == "3b0149cd57d4f848a420f9bd007ead56471bacaa3f74e559dff100b55062f981"
    )
    data = json.loads(raw, object_pairs_hook=unique)
    check(data)
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cosmetics", type=Path)
    args = parser.parse_args()
    data = load()
    if args.cosmetics:
        for month in MONTHS:
            require(
                simulate_month(month, source.load(args.cosmetics, month)) == data[month]
            )
    for mode in ("ten", "often"):
        print(mode, compare(data, mode))
    print("Four months, direct vs shared fee checks, eight pooled scenarios verified.")


if __name__ == "__main__":
    main()
