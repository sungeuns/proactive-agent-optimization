"""Daily signal-loss replay from anonymous grouped indicators. No network or prices in output."""

import argparse
import hashlib
import json
from collections import Counter
from datetime import date
from itertools import combinations
from pathlib import Path

from . import nativehistory as native

h = native.h
REPORT = h.OUT.with_name("wirehistory.json")
PLAN = h.PLAN.with_name("wirehistory-plan.ko.md")
PERIODS = (1, 2, 3, 7)
WINDOWS = {"early": (11, 17), "late": (18, 25)}
THRESHOLDS = (0, 10)
BUDGETS = (1, 2, 7)


def group(data, days):
    """Count equal histories of price-change and threshold indicators, by calendar day."""
    first = days[0]
    initial = data[first].prices
    counts = Counter()
    for product, prices in initial.items():
        if len(prices) != 1:
            continue
        opening = last = min(prices)
        previous = prices
        changed = refreshed = lower = ten = 0
        for day in days[1:]:
            amounts = data[day].prices.get(product, set())
            flag = 1 << ((day - first).days - 1)
            if len(amounts) == 1:
                amount = min(amounts)
                if amount != last:
                    changed |= flag
                if amounts != previous:
                    refreshed |= flag
                if amount < opening:
                    lower |= flag
                if 100 * amount <= 90 * opening:
                    ten |= flag
                last = amount
            previous = amounts
        counts[changed, refreshed, lower, ten] += 1
    return [[*pattern, n] for pattern, n in sorted(counts.items())]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def measure(folder):
    output = {"plan": digest(PLAN), "manifest": digest(h.OUT), "windows": {}}
    for seller in h.SELLERS:
        data = native.load(folder, seller)
        for label, (first, last) in WINDOWS.items():
            days = [
                d for d in data if date(2026, 12, first) <= d <= date(2026, 12, last)
            ]
            dates = [d.isoformat() for d in days]
            block = output["windows"].setdefault(label, {"dates": dates, "groups": {}})
            h.require(block["dates"] == dates)
            block["groups"][seller] = group(data, days)
    return output


def first(mask):
    """Least significant bit is the first calendar day after registration."""
    return mask & -mask


def dated(block):
    days = list(map(date.fromisoformat, block["dates"]))
    return [(d - days[0]).days for d in days[1:]]


def mask(days):
    return sum(1 << (d - 1) for d in days)


def patterns(block, seller=None):
    return [
        r
        for name, rows in block["groups"].items()
        if seller in (None, name)
        for r in rows
    ]


def verify(data):
    h.require(
        set(data) == {"plan", "manifest", "windows"}
        and data["plan"] == digest(PLAN)
        and data["manifest"] == digest(h.OUT)
        and data["windows"].keys() == WINDOWS.keys()
    )
    prior = native.verify(json.loads(native.OUT.read_bytes()))["sellers"]
    for label, (start, end) in WINDOWS.items():
        block = data["windows"][label]
        h.require(
            set(block) == {"dates", "groups"}
            and block["groups"].keys() == h.SELLERS.keys()
        )
        observed = mask(dated(block))
        for seller, rows in block["groups"].items():
            ref = prior[seller]
            h.require(
                block["dates"]
                == [
                    d for d in ref["dates"] if start <= date.fromisoformat(d).day <= end
                ]
            )
            cohort = ref["last_week" if label == "late" else "registered"]
            h.require(sum(r[-1] for r in rows) == cohort["registered"])
            h.require(
                rows == sorted(rows) and len(rows) == len({tuple(r[:4]) for r in rows})
            )
            for row in rows:
                h.require(len(row) == 5 and all(type(x) is int and x >= 0 for x in row))
                changed, refreshed, lower, ten, count = row
                h.require(
                    count > 0 and not ((changed | refreshed | lower | ten) & ~observed)
                )
                h.require(not (changed & ~refreshed or ten & ~lower))
                for bits in (lower, ten):
                    h.require(first(bits) & changed == first(bits))
            if label == "late":
                stream = cohort["without_stop"]
                h.require(
                    sum(c.bit_count() * n for c, _, _, _, n in rows)
                    == stream["all_days"]["changed_since_last_single"]
                )
                for i, pct in enumerate(THRESHOLDS):
                    checks = stream["thresholds"][str(pct)]
                    h.require(sum(r[-1] for r in rows if r[2 + i]) == checks["matches"])
                    h.require(
                        sum(r[-1] for r in rows if r[2 + i].bit_count() > 1)
                        == checks["another_single_day"]
                    )
    return data


def simulate(rows, observed, *, budget, mode="change", loss="match", poll=0, pct=0):
    """Policies see only signals and the current response. The target is for fault injection and scoring."""
    h.require(
        mode in ("poll", "change", "refresh", "retry")
        and loss in ("none", "match", "first")
    )
    h.require(budget in BUDGETS and pct in THRESHOLDS and not poll & ~observed)
    score = dict.fromkeys(
        (
            "registered",
            "targets",
            "signals",
            "dropped",
            "retries",
            "reads",
            "polls",
            "same",
            "by_next",
            "ever",
        ),
        0,
    )
    for change, refresh, lower, ten, n in rows:
        goal = ten if pct else lower
        hit = first(goal)
        signals = {"poll": 0, "change": change, "retry": change, "refresh": refresh}[
            mode
        ]
        missed = {"match": signals & hit, "first": first(signals), "none": 0}[loss]
        retry = (signals << 1) & observed if mode == "retry" else 0
        incoming = (signals & ~missed) | retry
        score["registered"] += n
        score["targets"] += n * bool(goal)
        # Signal production runs over the entire panel, without subscription feedback.
        score["signals"] += n * signals.bit_count()
        score["dropped"] += n * bool(missed)
        score["retries"] += n * retry.bit_count()
        pending = poll | incoming
        for _ in range(budget):
            bit = first(pending)
            if not bit:
                break
            pending ^= bit
            score["reads"] += n
            if not bit & incoming:
                score["polls"] += n
            if bit & goal:
                score["same"] += n * (bit == hit)
                score["by_next"] += n * (bit <= hit << 1)
                score["ever"] += n
                break
    return score


def candidates(block, budget=7, pct=0, loss="match", seller=None):
    days = dated(block)
    rows = patterns(block, seller)
    observed = mask(days)

    def run(mode, poll=0):
        return simulate(
            rows, observed, budget=budget, pct=pct, loss=loss, mode=mode, poll=poll
        )

    out = {m: run(m) for m in ("change", "refresh", "retry")}
    for period in PERIODS:
        for phase in range(period):
            scheduled = mask(d for d in days if d % period == phase)
            suffix = f"{period}/{phase}"
            out["poll/" + suffix] = run("poll", scheduled)
            if period > 1:
                out["hybrid/" + suffix] = run("change", scheduled)
    # An upper bound, not a method allowed to use future results at runtime.
    oracle = {}
    for size in range(1, min(len(days), budget) + 1):
        for dates in combinations(days, size):
            oracle[dates] = run("poll", mask(dates))
    return out, oracle


def sufficient(row, metric):
    return row["targets"] > 0 and row[metric] * 100 >= row["targets"] * 95


def compact(block, budget=7, pct=0, loss="match"):
    out, oracle = candidates(block, budget, pct, loss)
    daily = candidates(block, 7, pct, loss)[0]["poll/1/0"]

    def counts(r):
        return [r[key] for key in ("reads", "same", "by_next", "ever")]

    def best(metric):
        eligible = [(r["reads"], d) for d, r in oracle.items() if sufficient(r, metric)]
        return min(eligible) if eligible else None

    def gains(metric, initial):
        return [
            k
            for k, r in out.items()
            if sufficient(r, metric)
            and 10 * (r["reads"] + initial) <= daily["reads"] + initial
        ]

    return {
        "daily": counts(daily),
        "targets": daily["targets"],
        "registered": daily["registered"],
        "methods": {k: counts(v) for k, v in out.items()},
        "best_calendar_95": {m: best(m) for m in ("same", "by_next", "ever")},
        "tenfold_95": {
            m: {
                "later_reads": gains(m, 0),
                "including_initial": gains(m, daily["registered"]),
            }
            for m in ("same", "by_next", "ever")
        },
    }


def overview(data):
    result = {}
    for key, block in data["windows"].items():
        rows, _ = candidates(block)
        signals = {m: rows[m] for m in ("change", "refresh", "retry", "poll/1/0")}
        result[key] = {
            "dropped_match": signals,
            "normal": candidates(block, loss="none")[0]["change"],
            "ten_percent_retry": candidates(block, pct=10)[0]["retry"],
            "calendar_95": compact(block)["best_calendar_95"],
        }
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--replay",
        type=Path,
        help="Recompute and compare grouped indicators from 28 pinned CSVs",
    )
    parser.add_argument("--window", choices=WINDOWS)
    parser.add_argument("--budget", type=int, choices=BUDGETS, default=7)
    parser.add_argument("--pct", type=int, choices=THRESHOLDS, default=0)
    parser.add_argument("--loss", choices=("match", "none", "first"), default="match")
    args = parser.parse_args()
    dataset = verify(json.loads(REPORT.read_bytes()))
    if args.replay:
        h.require(measure(args.replay) == dataset)
    if args.window:
        report = compact(
            dataset["windows"][args.window], args.budget, args.pct, args.loss
        )
        report["columns"] = ["reads", "same", "by_next", "ever"]
    else:
        report = overview(dataset)
    print(json.dumps(report, indent=2))
