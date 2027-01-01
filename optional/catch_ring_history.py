"""One fresh read for a return below a private cap on daily New Offers snapshots."""

import argparse
import gzip
import hashlib
import json
from datetime import date
from itertools import groupby, product
from pathlib import Path

from tools.lantern_latch_pulse_gap_window_overlap_run import AGE
from tools.sale_times import unique

from . import patrol_history as daily
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

FILE = ROOT / "results/measured/catch-ring-history.json"
PLAN = ROOT / "research/catch-ring-history-plan.ko.md"
PLAN_SHA = "ee84572d13bd3996ed48ba76e26620c516682c10d1b34013fa2b97c4901e8615"
EXTRACT_SHA = "38aa58ae01808e6a3c1cd03429d2b408469ec59cf6e12b1a57bc2e79e7aeeb16"
READER_SHA = "7c04205804717aa4f0f89b71a6413644e440a8dc5b6238afc14d1a73ec2933f0"
PIN = "9325e394960f9aa6aaa56f4b6fba73a1a36085cf9d895bd3f9dd17a9ef082614"
DAYS = range(1, 8)
CAPS = (100, 105)
POLICIES = ("change", "decrease", "crossing")
CHANNELS = {"perfect": (-1,), "quarter_loss": range(4)}
FIELDS = [
    "unused",
    "outside",
    "visits",
    "history_dates",
    "missing",
    "empty",
    "first",
    "later",
    "first_day",
    "short",
    "gain",
    "loss",
    "amount_only_false",
    "lag_first",
    "lag_later",
    "lag_wrong",
    "lag_missing",
    "lag_outside",
]


def sources():
    need(AGE == 10800 and digest(PLAN.read_bytes()) == PLAN_SHA)
    need(digest(Path(daily.__file__).read_bytes()) == READER_SHA)
    raw = Path(__file__).read_bytes()
    marker = f'PIN = "{PIN}"'.encode()
    need(raw.count(marker) == 1)
    return {
        "plan": PLAN_SHA,
        "script": digest(raw.replace(marker, b"PIN = " + bytes([34, 34]))),
        "reader": READER_SHA,
        "archive": daily.ZIP_SHA,
        "daily_uncompressed": EXTRACT_SHA,
        "credit": daily.CREDIT,
        "unit": "Simulated 8-day watches. One registration, at most one later read. No messages sent.",
        "training": list(daily.WINDOWS[1]),
        "evaluation": list(daily.WINDOWS[2]),
        "age_seconds_sensitivity": AGE,
    }


def sample(stream, run):
    """Register by day zero alone. A missing quote or changed context stays missing."""
    a, b = ((date.fromisoformat(x) - daily.DAY0).days for x in daily.WINDOWS[run])
    days = daily.parse(stream)
    for start in range(a, b - 6, 8):
        if start not in days:
            continue
        week = [days.get(start + i, (None, {}, 0)) for i in range(8)]
        times = [t for t, _, _ in week]
        for seller, base in week[0][1].items():
            if isinstance(base, str):
                continue
            pairs = []
            for _, offers, _ in week:
                row = offers.get(seller)
                pairs.append(
                    row[:2] if isinstance(row, tuple) and row[2:] == base[2:] else None
                )
            yield times, pairs


def histories():
    # The gzip header can vary by machine. Verify the exact decompressed stream.
    with gzip.open(daily.CACHE, "rb") as stream:
        need(hashlib.file_digest(stream, "sha256").hexdigest() == EXTRACT_SHA)
    with gzip.open(daily.CACHE, "rb") as stream:
        rows = (line.rstrip(b"\n").split(b"\t") for line in stream)
        seen = set()
        for key, group in groupby(rows, key=lambda r: (r[0], r[1])):
            if key[0] == b"#":
                continue
            need(key not in seen and key[0] in (b"1", b"2"))
            seen.add(key)
            run = int(key[0])
            for times, pairs in sample(group, run):
                yield run, times, pairs


def episodes(totals, cap):
    """Label only runs that begin with an observed adjacent over-to-within pair."""
    labels = [0] * 8
    first = 0
    for d in DAYS:
        if totals[d] and totals[d] <= cap:
            if totals[d - 1] > cap:
                labels[d] = d
                first = first or d
            else:
                labels[d] = labels[d - 1]
    return first, labels


def trigger(totals, cap, lost):
    # Every delivered signal supplies the previous and current public pair.
    change = decrease = crossing = 0
    for d in DAYS:
        prev, curr = totals[d - 1], totals[d]
        if d % 4 == lost or not prev or not curr:
            continue
        if prev != curr:
            change = change or d
        if prev > curr:
            decrease = decrease or d
        if prev > cap >= curr:
            crossing = d
            break
    return change, decrease, crossing


def arm(weight):
    return {"weight": weight, **dict.fromkeys(FIELDS, 0)}


def panel():
    return {
        "training_first": [0] * 7,
        "chosen_day": None,
        "eligible": 0,
        "first_within_3h": 0,
        "short": 0,
        "short_ends_unknown": 0,
        "price_only": 0,
        "fee_only": 0,
        "both": 0,
        "dates": [arm(1) for _ in DAYS],
        "signals": {
            key: {
                delay: {policy: arm(len(phases)) for policy in POLICIES}
                for delay in ("now", "tomorrow")
            }
            for key, phases in CHANNELS.items()
        },
    }


def count(row, d, totals, cap, first, labels, short, fixed):
    """A visit reads the entire prefix. Later labels score held displays only."""
    hit = bool(first and 0 < d < 8 and labels[d] == first)
    row["gain"] += hit and not fixed
    row["loss"] += fixed and not hit
    if not d or d > 7:
        row["outside" if d else "unused"] += 1
        return
    row["visits"] += 1
    row["history_dates"] += d + 1
    if not labels[d]:
        row["missing" if not totals[d] else "empty"] += 1
        row["amount_only_false"] += 0 < totals[d] <= cap
        return
    row["first" if hit else "later"] += 1
    row["first_day"] += d == first
    row["short"] += short and hit
    if d == 7:
        row["lag_outside"] += 1
    elif not totals[d + 1]:
        row["lag_missing"] += 1
    elif totals[d + 1] != totals[d] or labels[d + 1] != labels[d]:
        row["lag_wrong"] += 1
    else:
        row["lag_first" if hit else "lag_later"] += 1


def evaluate(out, times, pairs, totals, cap):
    first, labels = episodes(totals, cap)
    fixed = bool(first and labels[out["chosen_day"]] == first)
    short = bool(first and first < 7 and totals[first + 1] > cap)
    if first:
        out["eligible"] += 1
        out["first_within_3h"] += times[first] - times[first - 1] <= AGE
        out["short"] += short
        out["short_ends_unknown"] += first == 7 or not totals[first + 1]
        p, fee = pairs[first - 1]
        q, shipping = pairs[first]
        out["fee_only" if p == q else "price_only" if fee == shipping else "both"] += 1
    for d, row in enumerate(out["dates"], 1):
        count(row, d, totals, cap, first, labels, short, fixed)
    for key, phases in CHANNELS.items():
        methods = out["signals"][key]
        for phase in phases:
            choices = trigger(totals, cap, phase)
            for name, day in zip(POLICIES, choices, strict=True):
                for delay, reads in enumerate(methods.values()):
                    d = day + delay if day else 0
                    count(reads[name], d, totals, cap, first, labels, short, fixed)


def choose(scores):
    return scores.index(max(scores)) + 1


def measure():
    cases = {str(c): panel() for c in CAPS}
    train = test = gaps = signal_bytes = 0
    for run, times, pairs in histories():
        totals = [sum(pair) if pair else 0 for pair in pairs]
        if run == 1:
            need(test == 0)
            train += 1
            for pct in CAPS:
                cap = totals[0] * pct // 100
                first, labels = episodes(totals, cap)
                if first:
                    scores = cases[str(pct)]["training_first"]
                    for d in DAYS:
                        scores[d - 1] += labels[d] == first
            continue
        if not test:
            need(train > 0)
            for out in cases.values():
                out["chosen_day"] = choose(out["training_first"])
        test += 1
        gaps += totals.count(0)
        for d in DAYS:
            packet = [d, pairs[d - 1], pairs[d]]
            signal_bytes += len(json.dumps(packet, separators=(",", ":")))
        for pct in CAPS:
            evaluate(cases[str(pct)], times, pairs, totals, totals[0] * pct // 100)
    for out in cases.values():
        dates = out["dates"]
        out["uniform"] = {k: sum(row[k] for row in dates) for k in dates[0]}
    # Each day is absent in exactly one of the four rotation phases.
    signals = {
        key: {
            "weight": len(phases),
            "issued": test * 7 * len(phases),
            "lost": test * 7 * (len(phases) == 4),
            "arrived": test * 7 * (3 if len(phases) == 4 else 1),
            "issued_bytes": signal_bytes * len(phases),
            "arrived_bytes": signal_bytes * (3 if len(phases) == 4 else 1),
        }
        for key, phases in CHANNELS.items()
    }
    return check(
        {
            "sources": sources(),
            "training_registrations": train,
            "evaluation_registrations": test,
            "missing_followup_dates": gaps,
            "signal_cost_per_policy": signals,
            "cap_percent": cases,
        }
    )


def check_arm(row, weight, n, out, fixed):
    exact(sorted(row), sorted(arm(weight)))
    need(all(type(v) is int and v >= 0 for v in row.values()))
    need(row["weight"] == weight)
    visits, first, later = row["visits"], row["first"], row["later"]
    need(visits + row["unused"] + row["outside"] == n * weight)
    need(2 * visits <= row["history_dates"] <= 8 * visits)
    need(visits == first + later + row["missing"] + row["empty"])
    need(first + later <= weight * out["eligible"])
    need(row["short"] <= min(row["first_day"], out["short"] * weight))
    need(row["first_day"] <= first)
    need(row["amount_only_false"] <= row["empty"])
    need(row["gain"] <= first and row["loss"] <= fixed * weight)
    need(first - fixed * weight == row["gain"] - row["loss"])
    need(first + later == sum(row[k] for k in FIELDS if k.startswith("lag_")))
    need(row["lag_first"] <= first and row["lag_later"] <= later)


def controls():
    """Independently scan back from every read in all 3^7 gap/low/high paths."""
    for path in product((0, 90, 110), repeat=7):
        totals = (100, *path)
        origins = [0]
        for day in DAYS:
            start = day
            while start and 0 < totals[start] <= 100:
                start -= 1
            known = start < day and totals[start] > 100
            origins.append(start + 1 if known else 0)
        first = next((d for d in origins if d), 0)
        need(episodes(totals, 100) == (first, origins))
        for lost in range(-1, 4):
            valid = [d for d in DAYS if d % 4 != lost and min(totals[d - 1 : d + 1])]
            expected = (
                next((d for d in valid if totals[d] != totals[d - 1]), 0),
                next((d for d in valid if totals[d] < totals[d - 1]), 0),
                next((d for d in valid if origins[d] == d), 0),
            )
            need(trigger(totals, 100, lost) == expected)


def check(doc):
    controls()
    exact(doc["sources"], sources())
    train, n = doc["training_registrations"], doc["evaluation_registrations"]
    need(train > 0 and n > 0 and 0 <= doc["missing_followup_dates"] <= n * 7)
    cost = doc["signal_cost_per_policy"]
    exact(sorted(cost), sorted(CHANNELS))
    for key, row in cost.items():
        w = len(CHANNELS[key])
        need(row["weight"] == w and row["issued"] == n * 7 * w)
        need(row["lost"] == (n * 7 if w == 4 else 0))
        need(row["arrived"] + row["lost"] == row["issued"])
        need(row["issued_bytes"] == w * cost["perfect"]["issued_bytes"] > 0)
        need(
            row["arrived_bytes"] * row["issued"] == row["arrived"] * row["issued_bytes"]
        )
    exact(sorted(doc["cap_percent"]), list(map(str, CAPS)))
    for out in doc["cap_percent"].values():
        training = out["training_first"]
        need(len(training) == 7 and all(0 <= v <= train for v in training))
        need(out["chosen_day"] == choose(training))
        k = out["eligible"]
        need(k == out["price_only"] + out["fee_only"] + out["both"] <= n)
        need(0 <= out["first_within_3h"] <= k)
        need(0 <= out["short"] + out["short_ends_unknown"] <= k)
        dates = out["dates"]
        need(len(dates) == 7)
        selected = dates[out["chosen_day"] - 1]
        fixed = selected["first"]
        need(selected["gain"] == selected["loss"] == 0)
        for d, row in enumerate(dates, 1):
            check_arm(row, 1, n, out, fixed)
            need(row["visits"] == n and row["history_dates"] == n * (d + 1))
        uniform = out["uniform"]
        exact(uniform, {key: sum(r[key] for r in dates) for key in dates[0]})
        check_arm(uniform, 7, n, out, fixed)
        need(uniform["first_day"] == k and uniform["short"] == out["short"])
        need(uniform["missing"] == doc["missing_followup_dates"])
        exact(sorted(out["signals"]), sorted(CHANNELS))
        for key, policy in out["signals"].items():
            exact(sorted(policy), ["now", "tomorrow"])
            for name, group in policy.items():
                exact(sorted(group), sorted(POLICIES))
                for method, row in group.items():
                    check_arm(row, len(CHANNELS[key]), n, out, fixed)
                    before = policy["now"][method]
                    need(before["visits"] == row["visits"] + row["outside"])
                    if name == "now":
                        need(row["missing"] == 0)
                    else:
                        need(row["first"] >= before["lag_first"])
            fast = policy["now"]
            need(
                fast["change"]["visits"]
                >= fast["decrease"]["visits"]
                >= fast["crossing"]["visits"]
            )
            cross = fast["crossing"]
            need(cross["empty"] == 0 and cross["first_day"] == cross["first"])
            if key == "perfect":
                need(cross["visits"] == cross["first"] == k)
                need(cross["short"] == out["short"])
    return doc


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    need(digest(raw) == PIN and canonical(doc) == raw)
    return check(doc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--measure", action="store_true")
    modes.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.measure:
        data = measure()
        with FILE.open("xb") as output:
            output.write(canonical(data))
        print(digest(FILE.read_bytes()))
    else:
        data = read()
        if args.replay:
            exact(measure(), data)
    print(
        "registrations",
        data["training_registrations"],
        data["evaluation_registrations"],
    )
    for cap, report in data["cap_percent"].items():
        fixed_day = report["chosen_day"]
        print(
            cap,
            "eligible",
            report["eligible"],
            "trained_day",
            fixed_day,
            "fixed",
            report["dates"][fixed_day - 1]["first"],
            "uniform",
            report["uniform"]["first"],
            "/ 7",
        )
        for condition, schedule in report["signals"].items():
            for timing, group in schedule.items():
                print(
                    condition,
                    timing,
                    [
                        (name, group[name]["first"], group[name]["weight"])
                        for name in POLICIES
                    ],
                )
