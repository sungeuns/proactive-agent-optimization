"""Exhaustive repeat-offer detection over a finite stock, price and recording model."""

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from itertools import product
from math import inf
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / "research/catch-renew-encore-gap-plan.ko.md"
RESULT = ROOT / "results/measured/catch-renew-encore-gap.json"
PLAN_HASH = "9c011322d1a9923de131899826ea0a552d952bf18d4676a93496f6c5984eabb1"
RESULT_HASH = "1659202975fc93558bf0d96b137db8570d026463d482bb45d7a456cfd3e4e861"
LOW = 10000
HIGH = 11000
# Negative indicates sold out at the displayed absolute amount. None is a gap.
STATES = LOW, LOW + 1, HIGH, -HIGH
WIDTHS = 1, 2, 3


def need(ok):
    if not ok:
        raise ValueError("Inconsistent repeat-offer evidence")


def peaks(rows, width, current, missing=0):
    """Public pairs (first revision, window floor), newest first. Middle rows only."""
    need(type(width) is int and width > 0 and current > 0)
    known = [p if p is not None else missing for p in rows]
    best = current
    out = []
    for i in range(len(known) - width, -1, -1):
        floor = min(known[i : i + width])
        if floor > best:
            out.append((i + 1, floor))
            best = floor
    return out


def above(pairs, last, budget):
    return any(index > last and price > budget for index, price in pairs)


def full(rows, budget, width=2, unknown=False):
    """Independent direct scan on the interval strictly after the receipt."""
    consecutive = 0
    for p in rows:
        over = unknown if p is None else p > budget
        if over:
            consecutive += 1
            if consecutive == width:
                return True
        else:
            consecutive = 0
    return False


def choices(suffix, last, budget, lower):
    two = lower[2]
    threshold = (105 * budget + 99) // 100
    visible = [p for p in suffix if p is not None]
    return {
        "endpoints": False,
        "last_tick": bool(suffix and (suffix[-1] or 0) > budget),
        "any_high": above(lower[1], last, budget),
        "any_two": sum(p > budget for p in visible) >= 2,
        "skip_gaps": full(visible, budget),
        "ignore_stock": full([abs(p or 0) for p in suffix], budget),
        "newest_pair": above(two[:1], last, budget),
        "peak_pair": above(two[-1:], last, budget),
        "private_bit": full(suffix, budget),
        "public_pairs": above(two, last, budget),
        "three": above(lower[3], last, budget),
        "pair_five_pct": above(two, last, threshold - 1),
    }


def false_claims(suffix, changes):
    for i in range(len(suffix) - changes + 1):
        if suffix[i : i + changes] == (LOW,) * changes:
            yield suffix[:i] + (HIGH,) * changes + suffix[i + changes :]


def attacks(suffix, budget, counts):
    """Count one vulnerable history per policy and size, not each possible edit."""
    for changes, c in counts.items():
        variants = list(false_claims(suffix, changes))
        c["negatives"] += 1
        c["editable"] += bool(variants)
        c["placements"] += len(variants)
        for label, threshold, width in (
            ("pair", budget, 2),
            ("three", budget, 3),
            ("pair_five_pct", (105 * budget + 99) // 100 - 1, 2),
        ):
            c[label] += any(full(v, threshold, width) for v in variants)


def cases(history, mask):
    for budget in (LOW, LOW + 1):
        for last, p in enumerate((LOW,) + history[:4]):
            if last not in mask and 0 < p <= budget:
                yield last, budget


def replay():
    groups = {}
    forged = {i: Counter() for i in (1, 2)}
    for size in (0, 1, 2):
        masks = [range(i, i + size) for i in range(1, 8 - size)] if size else [()]
        stats = Counter()
        methods = defaultdict(Counter)
        for history in product(STATES, repeat=6):
            for mask in masks:
                rows = tuple(None if i in mask else p for i, p in enumerate(history, 1))
                lo = {k: peaks(rows, k, LOW) for k in WIDTHS}
                hi = {k: peaks(rows, k, LOW, inf) for k in WIDTHS}
                stats["tables"] += 1
                stats["pairs"] += len(lo[2])
                stats["possible_pairs"] += len(hi[2])
                stats["different_tables"] += lo[2] != hi[2]
                for last, budget in cases(history, mask):
                    suffix = rows[last:]
                    for k in WIDTHS:
                        need(above(lo[k], last, budget) == full(suffix, budget, k))
                        need(
                            above(hi[k], last, budget) == full(suffix, budget, k, True)
                        )
                    truth = full(history[last:], budget)
                    lower = above(lo[2], last, budget)
                    upper = above(hi[2], last, budget)
                    need(lower <= truth <= upper)
                    stats["cases"] += 1
                    stats["true"] += truth
                    stats["uncertain"] += lower != upper
                    stats["uncertain_true"] += lower != upper and truth
                    if not size and not truth:
                        attacks(history[last:], budget, forged)
                    for name, pred in choices(suffix, last, budget, lo).items():
                        methods[name]["tp"] += pred and truth
                        methods[name]["fp"] += pred and not truth
                        methods[name]["fn"] += not pred and truth
        groups[str(size)] = {"stats": stats, "methods": methods}
    return {
        "plan": PLAN_HASH,
        "lost": groups,
        "forgery": {str(k): v for k, v in forged.items()},
    }


def validate(doc):
    need(doc["plan"] == PLAN_HASH)
    for size, n in enumerate((1, 6, 5)):
        group = doc["lost"][str(size)]
        stats, methods = group["stats"], group["methods"]
        need(stats["tables"] == n * 4**6)
        need(stats["uncertain_true"] <= stats["uncertain"] <= stats["cases"])
        need(methods["private_bit"] == methods["public_pairs"])
        need(methods["public_pairs"]["fp"] == 0)
        need(methods["public_pairs"]["fn"] == stats["uncertain_true"])
        for m in methods.values():
            need(min(m.values()) >= 0 and m["tp"] + m["fn"] == stats["true"])
            need(m["fp"] <= stats["cases"] - stats["true"])
    complete = doc["lost"]["0"]["stats"]
    for c in doc["forgery"].values():
        need(c["negatives"] == complete["cases"] - complete["true"])
        need(
            max(c["pair_five_pct"], c["three"])
            <= c["pair"]
            <= c["editable"]
            <= c["negatives"]
        )
    return doc


def verified():
    need(hashlib.sha256(PLAN.read_bytes()).hexdigest() == PLAN_HASH)
    need(hashlib.sha256(RESULT.read_bytes()).hexdigest() == RESULT_HASH)
    return validate(json.loads(RESULT.read_bytes()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    saved = verified()
    if args.replay:
        need(replay() == saved)
    for size, group in saved["lost"].items():
        print(size, group["stats"])
    print(saved["forgery"])
