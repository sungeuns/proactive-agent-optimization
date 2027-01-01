"""Replay seller-local price pages frozen at a chronological train/test boundary."""

import argparse
import csv
import io
import json
import random
import re
from array import array
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from typing import NamedTuple
from zipfile import ZipFile

from optional import grocery

REPORT = grocery.ROOT / "results/churn-groups.json"
DAILY = "beaf17901b2d6ce371d242701e780606bdae1700aeb9e96a859b02d599deb348"
ONLINE = "bcc89ace43e007b6c2efc5d9bbf0259449585060b85a4d1c7b2c92161ba7c272"
WIDTHS = (4, 8, 16, 32)
ORDERS = ("fixed", "random", "price", "state", "pattern")


def daily():
    if grocery.digest(grocery.MALAYSIA.read_bytes()) != DAILY:
        raise ValueError("Expected January 2025 PriceCatcher")
    sites = defaultdict(dict)
    rows = 0
    calendar = {f"2025-01-{day + 1:02}": day for day in range(31)}
    with grocery.MALAYSIA.open(encoding="utf-8-sig") as raw:
        reader = csv.reader(raw)
        if next(reader) != ["date", "premise_code", "item_code", "price"]:
            raise ValueError("Unexpected columns")
        for date, seller, product, value in reader:
            rows += 1
            inventory = sites[int(seller)]
            item = int(product)
            if item not in inventory:
                inventory[item] = array("i", [0]) * 31
            series = inventory[item]
            index = calendar[date]
            price = round(float(value) * 100)
            if series[index] or price <= 0:
                raise ValueError("Ambiguous daily observation")
            series[index] = price
    return study(sites, 14, 31) | {"sha256": DAILY, "source_cells": rows}


def appliances():
    with ZipFile(grocery.ONLINE) as archive:
        names = sorted(
            n for n in archive.namelist() if re.fullmatch(r"prices/[0-9]+\.csv", n)
        )
        tables = [archive.read(n) for n in names]
    if grocery.digest("\n".join(map(grocery.digest, tables)).encode()) != ONLINE:
        raise ValueError("Expected the V2 price tables")
    sites = defaultdict(dict)
    count = 0
    first = datetime(2015, 7, 24, 1)  # noqa: DTZ001 - offset not in data
    labels = [
        (first + timedelta(hours=6 * t)).strftime("%d/%m/%y %H:%M") for t in range(324)
    ]
    for name, table in zip(names, tables, strict=True):
        item = int(name[7:-4])
        reader = csv.reader(io.StringIO(table.decode()), delimiter=";")
        sellers = [int(v) for v in next(reader)[1:]]
        columns = [array("i") for _ in sellers]
        for label, row in zip(labels, reader, strict=True):
            if row[0].strip() != label:
                raise ValueError("Unexpected appliance timestamp")
            for col, price in zip(columns, row[1:], strict=True):
                count += 1
                col.append(
                    0 if price.strip() in ("", "NaN") else round(float(price) * 100)
                )
        for seller, col in zip(sellers, columns, strict=True):
            if any(col):
                sites[seller][item] = col
    return study(sites, 216, 324) | {"sha256": ONLINE, "source_cells": count}


def study(sites, split, length):
    panel = analyze(sites, split, length)
    # A separate training-only cohort neutralizes differences in observation cadence.
    # All subsequent gaps in this cohort still count in the test period.
    # Eight training slots in the appliance archive have no prices anywhere.
    # Keep those slots in the rate calculations. Exclude them only from eligibility.
    populated = [
        t
        for t in range(split)
        if any(v[t] for inventory in sites.values() for v in inventory.values())
    ]
    panel["populated_training_slots"] = len(populated)
    continuous = {
        seller: {key: v for key, v in products.items() if all(v[t] for t in populated)}
        for seller, products in sites.items()
    }
    panel["dense"] = analyze(
        {seller: items for seller, items in continuous.items() if items}, split, length
    )
    return panel


def layouts(training, seed):
    """Input contains only the observed training inventory and its initial samples."""
    items = sorted(training)
    shuffled = items.copy()
    random.Random(seed).shuffle(shuffled)
    pairs, changed, states, mask = {}, {}, {}, {}
    for item, series in training.items():
        pairs[item] = changed[item] = states[item] = mask[item] = 0
        prior = None
        for price in series:
            mask[item] = 2 * mask[item] + bool(price)
            if prior is not None:
                states[item] += prior != price
                if price and prior:
                    pairs[item] += 1
                    changed[item] += prior != price
            prior = price
    pooled = sum(changed.values()) / max(1, sum(pairs.values()))
    rate = {i: (changed[i] + 4 * pooled) / (pairs[i] + 4) for i in items}
    return {
        "fixed": items,
        "random": shuffled,
        "price": sorted(items, key=lambda i: -rate[i]),
        "state": sorted(items, key=lambda i: -states[i]),
        "pattern": sorted(items, key=lambda i: (mask[i], -rate[i])),
    }


class Trace(NamedTuple):
    changed: int
    missing: int
    drop: int


def transition(series, totals):
    """One bit per held-out transition. A zero price means no usable observation."""
    old = series[0]
    changed = missing = drop = 0
    for t, price in enumerate(series[1:]):
        bit = 1 << t
        if not price:
            missing |= bit
        if old != price:
            changed |= bit
            if not price:
                totals["withdrawals"] += 1
            elif not old:
                totals["appeared"] += 1
            else:
                totals["changed_prices"] += 1
                if 10 * price <= 9 * old:
                    totals["drops_10"] += 1
                    drop |= bit
        elif price:
            totals["same_prices"] += 1
        else:
            totals["both_unknown"] += 1
        old = price
    return Trace(changed, missing, drop)


def add_page(stats, rows, ticks):
    changed = missing = 0
    for row in rows:
        changed |= row.changed
        missing |= row.missing
    sent = changed.bit_count()
    strict = (changed | missing).bit_count()
    stats["pages"] += ticks
    stats["unchanged"] += ticks - sent
    stats["unchanged_all_known"] += ticks - strict
    stats["sent_rows"] += sent * len(rows)
    stats["strict_sent_rows"] += strict * len(rows)
    stats["retained_drops"] += sum((row.drop & changed).bit_count() for row in rows)


def count_pages(order, traces, width, ticks):
    stats = Counter()
    for start in range(0, len(order), width):
        add_page(stats, [traces[i] for i in order[start : start + width]], ticks)
    return stats


def analyze(sites, split, length):
    ticks = length - split
    totals = Counter()
    fallback = Counter()
    trials = defaultdict(Counter)
    for seller, inventory in sites.items():
        training = {}
        traces = {}
        for i, series in inventory.items():
            if len(series) != length:
                raise ValueError("Incomplete calendar")
            history = series[:split]
            if any(history):
                training[i] = history
                traces[i] = transition(series[split - 1 :], totals)
            else:
                # New items enter as separate pages at first observation, in every arm.
                first = next(j for j, price in enumerate(series) if price)
                trace = transition(series[first - 1 :], totals)
                add_page(fallback, [trace], length - first)
                totals["late_items"] += 1
        if not training:
            continue
        totals["frozen_items"] += len(training)
        totals["frozen_sellers"] += 1
        orders = layouts(training, 553 + seller)
        for name, width in (("1", 1), ("all", len(training))):
            trials[name].update(count_pages(orders["fixed"], traces, width, ticks))
        for width in WIDTHS:
            fixed = None
            for name in ORDERS:
                row = count_pages(orders[name], traces, width, ticks)
                if fixed is None:
                    fixed = row["sent_rows"]
                diff = row["sent_rows"] - fixed
                row["tied" if not diff else "lower" if diff < 0 else "higher"] = 1
                trials[f"{width}.{name}"].update(row)
    for row in trials.values():
        row.update(fallback)
    panel = {
        "sellers": len(sites),
        "train": split,
        "test": ticks,
        "events": dict(totals),
        "late_pages": fallback["pages"],
        "counts": dict(trials),
    }
    panel["metrics"] = summarize(panel)
    return panel


def summarize(panel):
    rows = panel["counts"]
    events = Counter(panel["events"])
    single = rows["1"]
    expected = {"1", "all"} | {f"{w}.{name}" for w in WIDTHS for name in ORDERS}
    if set(rows) != expected:
        raise ValueError("Unexpected layouts")
    if (
        single["pages"] != panel["test"] * events["frozen_items"] + panel["late_pages"]
        or rows["all"]["pages"]
        != panel["test"] * events["frozen_sellers"] + panel["late_pages"]
        or single["pages"] != single["sent_rows"] + single["unchanged"]
        or single["pages"] != single["strict_sent_rows"] + single["unchanged_all_known"]
        or events["drops_10"] > events["changed_prices"]
        or single["sent_rows"]
        != events["changed_prices"] + events["appeared"] + events["withdrawals"]
        or single["unchanged"] != events["same_prices"] + events["both_unknown"]
        or single["unchanged_all_known"] != events["same_prices"]
    ):
        raise ValueError("Inconsistent event counts")
    metrics = {}
    for key, row in rows.items():
        ref = rows[key.split(".")[0] + ".fixed"] if "." in key else row
        if not (
            row["retained_drops"] == events["drops_10"]
            and 0 <= row["unchanged_all_known"] <= row["unchanged"] <= row["pages"]
            and single["sent_rows"]
            <= row["sent_rows"]
            <= row["strict_sent_rows"]
            <= single["pages"]
            and row["pages"] == ref["pages"]
            and row["pages"] <= single["pages"]
            and (
                "." not in key
                or sum(row.get(k, 0) for k in ("lower", "tied", "higher"))
                == events["frozen_sellers"]
            )
        ):
            raise ValueError("Inconsistent replay")
        metrics[key] = {
            "request_factor": round(single["pages"] / row["pages"], 6),
            "unchanged_fraction": round(row["unchanged"] / row["pages"], 6),
            "known_fraction": round(row["unchanged_all_known"] / row["pages"], 6),
            "conditional_rows_vs_fixed": round(row["sent_rows"] / ref["sent_rows"], 6)
            if ref["sent_rows"]
            else None,
            "strict_rows_vs_fixed": round(
                row["strict_sent_rows"] / ref["strict_sent_rows"], 6
            )
            if ref["strict_sent_rows"]
            else None,
            "cost4_vs_single": round(
                (4 * row["pages"] + row["sent_rows"])
                / (4 * single["pages"] + single["sent_rows"]),
                6,
            ),
        }
    return metrics


def encode(data):
    return (json.dumps(data, indent=2, sort_keys=True) + "\n").encode()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--save", action="store_true")
    action.add_argument("--check", action="store_true")
    parser.add_argument(
        "--replay", action="store_true", help="Read both original local archives"
    )
    args = parser.parse_args()
    if args.replay:
        results = {"daily": daily(), "appliances": appliances()}
        if args.save:
            REPORT.write_bytes(encode(results))
        elif REPORT.read_bytes() != encode(results):
            raise SystemExit("Replay differs")
    elif args.save:
        parser.error("Need --replay to save")
    else:
        results = json.loads(REPORT.read_bytes())
        for name, digest in (("daily", DAILY), ("appliances", ONLINE)):
            source = results[name]
            if source["sha256"] != digest:
                raise SystemExit("Unexpected source")
            for panel in (source, source["dense"]):
                if summarize(panel) != panel["metrics"]:
                    raise SystemExit("Inconsistent aggregate")
    print({k: v["events"] for k, v in results.items()})


if __name__ == "__main__":
    main()
