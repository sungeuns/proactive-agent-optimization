"""Count public price signals and simulated check dates on the receipt panel."""

import argparse
import gzip
import hashlib
import json
from collections import defaultdict
from itertools import groupby

from . import lantern_latch_receipt_field as field
from . import lantern_tag_panel as daily
from . import patrol_history as raw

OUT = field.OUT.with_name("lantern-latch-receipt-wake.json")
PLAN = field.PLAN.with_name("lantern-latch-receipt-wake-plan.ko.md")
PLAN_SHA = "ac7c0ba500cd8b5b4d5b1fda2161cf17bc909b7087b9cee980fff5e3bfebec42"
PIN = "c237112b01102aa832bcc79dceaf963c03c1d44dd3547da34a8fa043c042349e"
DAYS = frozenset(range(1, 22))
WEEK = frozenset((7, 14, 21))
LOSSES = {"perfect": frozenset(), "lost_8_14": frozenset(range(8, 15))}
MODES = ("daily", "weekly", "change", "fall", "fall_weekly", "product", "five")
COUNTS = (
    "signals",
    "lost",
    "arrived",
    "scheduled",
    "overlap",
    "visits",
    "visited_watches",
    "first",
    "delayed",
    "missed",
    "lag_days",
    "rescued_weekly",
)


def need(value):
    if not value:
        raise ValueError("Inconsistent wake schedule evidence")


def signals(pairs):
    """Public decisions only. No user, watch threshold or episode input."""
    result = {mode: set() for mode in MODES}
    for day in range(1, len(pairs)):
        total, before = sum(pairs[day]), sum(pairs[day - 1])
        if total != before:
            result["change"].add(day)
        if total < before:
            result["fall"].add(day)
            result["fall_weekly"].add(day)
        if pairs[day][0] < pairs[day - 1][0]:
            result["product"].add(day)
        if 100 * total <= 95 * before:
            result["five"].add(day)
    return result


def empty():
    return {
        "registrations": 0,
        "episodes": 0,
        "scenarios": {
            case: {
                mode: dict.fromkeys(COUNTS, 0) | {"lags": [0] * 21} for mode in MODES
            }
            for case in LOSSES
        },
    }


def discovered(visits, origins):
    """Earliest visit to each still-live interval, in registration-relative days."""
    found = {}
    for day in sorted(visits):
        if day in origins:
            found.setdefault(origins[day], day)
    return found


def record(report, pairs):
    need(len(pairs) == 22)
    totals = list(map(sum, pairs))
    cap = totals[0] * 95 // 100
    need(cap > 0)
    public = signals(pairs)
    expected = {}
    for d in range(1, len(totals)):
        if totals[d] <= cap:
            expected[d] = expected.get(d - 1, d)
    origins = dict(field.recover(totals, cap)) if expected else {}
    need(origins == expected)
    episodes = set(origins.values())
    weekly = discovered(WEEK, origins)
    report["registrations"] += 1
    report["episodes"] += len(episodes)
    scheduled = {"daily": DAYS, "weekly": WEEK, "fall_weekly": WEEK}
    for case, lost in LOSSES.items():
        for mode, row in report["scenarios"][case].items():
            regular = scheduled.get(mode, frozenset())
            sent = public[mode]
            arrived = sent - lost
            visits = regular | arrived
            found = discovered(visits, origins)
            row["signals"] += len(sent)
            row["lost"] += len(sent) - len(arrived)
            row["arrived"] += len(arrived)
            row["scheduled"] += len(regular)
            row["overlap"] += len(regular & arrived)
            row["visits"] += len(visits)
            row["visited_watches"] += bool(visits)
            row["missed"] += len(episodes) - len(found)
            row["rescued_weekly"] += len(found.keys() - weekly.keys())
            for origin, day in found.items():
                lag = day - origin
                row["lags"][lag] += 1
                row["lag_days"] += lag
                row["delayed" if lag else "first"] += 1


def panel(rows, run):
    start, end = map(daily.day_number, raw.WINDOWS[int(run)])
    results = empty()
    for _, days in daily.products(rows):
        vendors = defaultdict(dict)
        for day, (_, offers, _) in days.items():
            if start <= day <= end:
                for seller, item in offers.items():
                    if not isinstance(item, str):
                        vendors[seller][day] = item
        for vendor in vendors.values():
            pairs = field.timeline(vendor)
            if pairs:
                record(results, pairs)
    return results


def report():
    need(raw.digest(PLAN) == PLAN_SHA)
    original = field.read()
    with gzip.open(raw.CACHE, "rb") as f:
        need(hashlib.file_digest(f, "sha256").hexdigest() == original["daily_sha256"])
    runs = {}
    with gzip.open(raw.CACHE, "rb") as f:
        lines = (s.rstrip(b"\n").split(b"\t") for s in f)
        for k, rows in groupby(lines, key=lambda r: r[0]):
            if k == b"#":
                continue
            run = k.decode()
            need(run in ("1", "2") and run not in runs)
            runs[run] = panel(rows, run)
    doc = {
        "plan_sha256": PLAN_SHA,
        "field_sha256": field.PIN,
        "daily_sha256": original["daily_sha256"],
        "credit": raw.CREDIT,
        "scope": "Observed daily prices and shipping. Hypothetical checks, signal loss and discovery. No measured network, notification or attention.",
        "runs": runs,
    }
    check(doc)
    return doc


def check(doc):
    source = field.read()
    need(doc["plan_sha256"] == raw.digest(PLAN) == PLAN_SHA)
    need(doc["field_sha256"] == field.PIN and doc["credit"] == raw.CREDIT)
    need(doc["daily_sha256"] == source["daily_sha256"])
    need(set(doc["runs"]) == {"1", "2"})
    for run, group in doc["runs"].items():
        ref = source["runs"][run]["7"]["counts"]
        n, count = group["registrations"], group["episodes"]
        need(n == ref["tracks"] and count == ref["started"])
        frames = group["scenarios"]
        need(set(frames) == set(LOSSES))
        clean = frames["perfect"]
        for case, modes in frames.items():
            need(set(modes) == set(MODES))
            for mode, row in modes.items():
                need(set(row) == {*COUNTS, "lags"} and len(row["lags"]) == 21)
                need(
                    all(
                        type(x) is int and x >= 0
                        for x in [*row["lags"], *(row[k] for k in COUNTS)]
                    )
                )
                need(
                    row["scheduled"]
                    == n * {"daily": 21, "weekly": 3, "fall_weekly": 3}.get(mode, 0)
                )
                need(
                    row["signals"]
                    == row["lost"] + row["arrived"]
                    == clean[mode]["signals"]
                )
                need(row["lost"] <= n * len(LOSSES[case]))
                need(row["overlap"] <= min(row["scheduled"], row["arrived"]))
                need(
                    row["visits"]
                    == row["scheduled"] + row["arrived"] - row["overlap"]
                    <= n * 21
                )
                need(row["visited_watches"] <= min(n, row["visits"]))
                need(row["first"] == row["lags"][0] <= clean[mode]["first"])
                need(row["delayed"] == sum(row["lags"][1:]))
                need(row["missed"] == count - sum(row["lags"]) >= clean[mode]["missed"])
                need(row["lag_days"] == sum(i * v for i, v in enumerate(row["lags"])))
                need(row["rescued_weekly"] <= ref["expired"])
            for key in ("daily", "weekly"):
                need(modes[key] == clean[key] and modes[key]["signals"] == 0)
            need(modes["weekly"]["missed"] == ref["expired"])
            need(
                modes["fall_weekly"]["missed"] + modes["fall_weekly"]["rescued_weekly"]
                == ref["expired"]
            )
            need(modes["fall"]["arrived"] == modes["fall_weekly"]["arrived"])
            need(
                modes["five"]["signals"]
                <= modes["fall"]["signals"]
                <= modes["change"]["signals"]
            )
        for mode in ("daily", "change", "fall", "fall_weekly"):
            need(
                clean[mode]["first"] == count
                and clean[mode]["rescued_weekly"] == ref["expired"]
            )


def read():
    body = OUT.read_bytes()
    need(hashlib.sha256(body).hexdigest() == PIN)
    data = json.loads(body)
    need(body == daily.canonical(data))
    check(data)
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    saved = read()
    if parser.parse_args().replay:
        need(saved == report())
    for k, group in saved["runs"].items():
        print(
            k,
            group["registrations"],
            group["episodes"],
            group["scenarios"]["perfect"]["fall"],
        )
