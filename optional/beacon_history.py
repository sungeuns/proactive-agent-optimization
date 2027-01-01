"""Reconcile final lost price increases. No prices, item IDs or live requests in output."""

import argparse
import csv
import hashlib
import json
from collections import Counter
from datetime import date
from decimal import Decimal
from itertools import pairwise
from pathlib import Path

from tools.sale_times import require, unique

from . import nativehistory as n
from .basket_history import MONTHS, SOURCES

h = n.h
OUT = h.OUT.with_name("beacon-history.json")
MY = SOURCES / "pricecatcher_2026-11.csv"
BUCKETS = (1, 16, 256, 4096)
WINDOW = range(18, 26)
H = len(WINDOW) - 1
PERIODS = (1, 2, 3, 7)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def shift(folder):
    kept = {}
    counts = Counter()
    for seller in h.SELLERS:
        data = n.load(folder, seller)
        days = [data[date(2026, 12, day)].prices for day in WINDOW]
        for key, initial in days[0].items():
            if len(initial) != 1:
                continue
            counts["initial"] += 1
            cells = [d.get(key, set()) for d in days]
            if not all(cells):
                counts["absent"] += 1
            elif any(len(c) != 1 for c in cells):
                counts["ambiguous"] += 1
            else:
                kept[seller, key] = tuple(min(c) for c in cells)
    return kept, dict(counts)


def malaysia(path):
    require(digest(path) == MONTHS["2026-11"])
    inventory = {}
    lines = 0
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = csv.reader(stream)
        require(next(rows) == ["date", "premise_code", "item_code", "price"])
        prior = 0
        for stamp, site, item, raw in rows:
            lines += 1
            day = int(stamp[-2:])
            require(stamp == f"2026-11-{day:02}" and prior <= day <= 30)
            prior = day
            if day not in WINDOW:
                continue
            key = (site, item)
            if day == WINDOW.start:
                require(key not in inventory)
                inventory[key] = [0] * len(WINDOW)
            if key in inventory:
                price = Decimal(raw) * 100
                index = day - WINDOW.start
                require(price == int(price) > 0 and not inventory[key][index])
                inventory[key][index] = int(price)
    kept = {k: tuple(v) for k, v in inventory.items() if all(v)}
    return kept, {
        "initial": len(inventory),
        "absent": len(inventory) - len(kept),
        "source_rows": lines,
    }


def slot(key):
    """Use the same ordering for all hash widths. One public index per panel."""
    return int.from_bytes(
        hashlib.sha256(json.dumps(key, separators=(",", ":")).encode()).digest()[:2],
        "big",
    )


def project(series):
    """Summarize collisions for every possible interval before seeing any schedule."""
    days = [Counter(up=0, down=0, lost=0, exit=0) for _ in range(H)]
    products = []
    for key, line in series.items():
        require(len(line) == H + 1)
        changed = 0
        for j, (a, b) in enumerate(pairwise(line)):
            if a != b:
                changed |= 1 << j
                days[j]["up" if b > a else "down"] += 1
        last = changed.bit_length()
        lost = 0
        if last and line[last] > line[last - 1]:
            lost = 1 << (last - 1)
            days[last - 1]["lost"] += 1
            days[last - 1]["exit"] += int(line[last - 1] < line[0] <= line[last])
        products.append((slot(key), changed, lost))

    collision = {}
    for bins in BUCKETS:
        count = Counter()
        changed_slots = [set() for _ in days]
        lost_slots = [set() for _ in days]
        delivered = [Counter() for _ in days]
        for code, change, lost in products:
            b = code % bins
            count[b] += 1
            for j in range(H):
                if change >> j & 1:
                    changed_slots[j].add(b)
                    if lost >> j & 1:
                        lost_slots[j].add(b)
                    else:
                        delivered[j][b] += 1
        # A checkpoint rechecks all products sharing a touched slot, except
        # those with an independent fresh read on the checkpoint day itself.
        touched, gap = [], []
        for end in range(H):
            dirty, missing = set(), set()
            for start in range(end, -1, -1):
                dirty |= changed_slots[start]
                missing |= lost_slots[start]
                touched.append(sum(count[b] - delivered[end][b] for b in dirty))
                gap.append(sum(count[b] - delivered[end][b] for b in missing))
        collision[str(bins)] = {"used": len(count), "dirty": touched, "gap": gap}
    return {
        "complete": len(products),
        "days": list(map(dict, days)),
        "slots": collision,
    }


def collect(folder=h.FOLDER, path=MY):
    panels = {}
    for name, source, where in (("shift", shift, folder), ("malaysia", malaysia, path)):
        series, meta = source(where)
        panels[name] = meta | project(series)
    return {
        "shift_manifest": digest(h.OUT),
        "malaysia_csv": digest(path),
        "panels": panels,
    }


# Pin the anonymized daily counts and per-interval collision totals.
PIN = "74723f41a47403349ba34bda82cfb1b0cf12c6feb25db9adfeb92f81c4202f83"


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()


def checkpoints(period, phase):
    return [j for j in range(H) if (j + 1) % period == phase]


def latency(days, schedule):
    """Censor at the panel boundary. No price or event can be inferred after day H."""
    delays = Counter()
    caught = crossings = stale = exit_stale = 0
    for j, d in enumerate(days):
        due = next((i for i in schedule if i >= j), H)
        if due < H:
            caught += d["lost"]
            crossings += d["exit"]
            if d["lost"]:
                delays[str(due - j)] += d["lost"]
        stale += (due - j) * d["lost"]
        exit_stale += (due - j) * d["exit"]
    return {
        "delays": dict(delays),
        "recovered": caught,
        "stale_days": stale,
        "exit_recovered": crossings,
        "exit_stale_days": exit_stale,
    }


def checkpoint_reads(p, schedule, mode, bins=None):
    """Reads *in addition* to delivered notifications. Deduplicate only on the same day."""
    if mode == "sku":
        return latency(p["days"], schedule)["recovered"]
    total = start = 0
    for end in schedule:
        if mode == "all":
            d = p["days"][end]
            total += p["complete"] - (d["up"] + d["down"] - d["lost"])
        else:
            ix = end * (end + 1) // 2 + (end - start)
            total += p["slots"][str(bins)][mode][ix]
        start = end + 1
    return total


def cost(size, gets, messages=0, slots=0, batches=0, extra=0, lost=0):
    """Uncompressed body model with a pre-agreed fixed ordinal for each catalog item."""
    baseline = H * size
    metadata = 12 * messages + 8 * slots * batches + extra

    def target(x):
        margin = baseline - x * gets
        return (x * metadata + margin - 1) // margin if margin > 0 else None

    return {
        "gets": gets,
        "messages": messages,
        "lost_messages": lost,
        "batch_gets": batches,
        "body_bytes": metadata,
        "body_bytes_if_dropped_on_wire": metadata + 12 * lost,
        "initial_vector_bytes": slots * 8,
        "x_requests": round(baseline / (gets + batches), 3),
        "x_requests_with_enrollment": round(
            (baseline + size) / (size + gets + batches + int(bool(slots))), 3
        ),
        "x_body_1k": round(1024 * baseline / (1024 * gets + metadata), 3),
        "min_price_bytes_for_10x": target(10),
        "min_price_bytes_for_100x": target(100),
    }


def compare(p):
    days, size = p["days"], p["complete"]
    daily = checkpoints(1, 0)
    changes = sum(d["up"] + d["down"] for d in days)
    missed = sum(d["lost"] for d in days)
    delivered = changes - missed
    methods = {
        "daily": cost(size, H * size),
        "complete_signal": cost(size, changes, changes),
        "lost_signal": cost(size, delivered, delivered, lost=missed),
        "perfect_daily_list": cost(size, changes, batches=H, extra=4 * changes),
        "daily_vector": cost(size, changes, slots=size, batches=H),
        "lost_plus_vector": cost(size, changes, delivered, size, H, lost=missed),
        # A lost update before either channel sees it is indistinguishable
        # from a stable product. The daily independent channel no longer helps.
        "shared_source_loss": cost(size, delivered, delivered, size, H),
    }
    for b in BUCKETS:
        for mode in ("dirty", "gap"):
            paid = delivered + checkpoint_reads(p, daily, mode, b)
            require(changes <= paid <= H * size)
            methods[f"{mode}_{b}"] = cost(size, paid, delivered, b, H, lost=missed) | {
                "unrelated": paid - changes
            }
    for key, row in methods.items():
        failed = key in ("lost_signal", "shared_source_loss")
        row.update(
            missed_at_end=missed if failed else 0,
            stale_days=latency(days, [])["stale_days"] if failed else 0,
        )
    calendar = {}
    for period in PERIODS:
        phases = []
        for phase in range(period):
            when = checkpoints(period, phase)
            r = latency(days, when)
            paid = delivered + r["recovered"]
            phases.append(
                r
                | {
                    "checkpoints": [19 + i for i in when],
                    "sku_gets": paid,
                    "sku_metadata": 8 * size * len(when) + 12 * delivered,
                    "all_gets": delivered + checkpoint_reads(p, when, "all"),
                    "dirty_4096_gets": delivered
                    + checkpoint_reads(p, when, "dirty", 4096),
                    "gap_4096_gets": delivered + checkpoint_reads(p, when, "gap", 4096),
                }
            )
        calendar[str(period)] = phases
    return {
        "changes": changes,
        "terminal_increases": missed,
        "terminal_exits": sum(d["exit"] for d in days),
        "without_reconciliation": latency(days, []),
        "daily": methods,
        "calendar": calendar,
    }


def analyze(data):
    require(hashlib.sha256(canonical(data)).hexdigest() == PIN)
    require(data["shift_manifest"] == digest(h.OUT))
    require(data["malaysia_csv"] == MONTHS["2026-11"])
    summaries = {}
    for name, p in data["panels"].items():
        require(p["complete"] + p["absent"] + p.get("ambiguous", 0) == p["initial"])
        require(len(p["days"]) == H)
        for j, day in enumerate(p["days"]):
            require(
                0
                <= day["exit"]
                <= day["lost"]
                <= day["up"]
                <= p["complete"] - day["down"]
            )
            if j == H - 1:
                require(day["lost"] == day["up"])
        for bins, slot_data in p["slots"].items():
            require(0 < slot_data["used"] <= int(bins))
            require(len(slot_data["gap"]) == H * (H + 1) // 2)
            require(
                all(
                    0 <= g <= d <= p["complete"]
                    for g, d in zip(slot_data["gap"], slot_data["dirty"], strict=True)
                )
            )
        summaries[name] = compare(p)
    return {
        "licenses": {"shift": "CC BY-NC-SA 3.0 IGO", "malaysia": "CC BY 4.0"},
        "inputs": data,
        "comparison": summaries,
    }


def report():
    data = json.loads(OUT.read_bytes(), object_pairs_hook=unique)
    expected = analyze(data["inputs"])
    require(canonical(data) == canonical(expected))
    return expected


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group()
    mode.add_argument("--measure", action="store_true")
    mode.add_argument("--replay", action="store_true")
    cli.add_argument("--shift", type=Path, default=h.FOLDER)
    cli.add_argument("--malaysia", type=Path, default=MY)
    args = cli.parse_args()
    if args.replay or args.measure:
        result = analyze(collect(args.shift, args.malaysia))
        if args.replay:
            require(canonical(result) == canonical(report()))
        else:
            OUT.write_text(json.dumps(result, sort_keys=True, indent=2) + "\n")
    for name, r in report()["comparison"].items():
        print(
            name,
            r["changes"],
            "changes,",
            r["terminal_increases"],
            "final increases,",
            r["without_reconciliation"]["stale_days"],
            "stale product-days",
        )


if __name__ == "__main__":
    main()
