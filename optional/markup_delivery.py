"""Separate delivery and display decisions for the paired synthetic sale."""

import argparse
import json
from datetime import datetime, timedelta
from hashlib import sha256
from itertools import product

from optional import catch_markup_trial as trial

PLAN = trial.ROOT / "research/markup-delivery-plan.ko.md"
OUT = trial.ROOT / "results/markup-delivery.json"
TRANSITS = (30, 50, 70)
OFFSETS = (-10, 0, 10)
RULES = ("immediate", "reserve", "inbox", "bounded")
COLUMNS = (
    "transit_ms",
    "clock_offset_ms",
    "rule",
    "valid_receipts",
    "expired_receipts",
    "valid_displays",
    "expired_displays",
    "lost_timely_displays",
    "control_receipts",
    "control_displays",
)


def send(rule, local_time):
    return rule != "reserve" or local_time + 50_000 < trial.END


def display(rule, local_time):
    if rule == "bounded":
        return local_time + 10_000 < trial.END
    return rule != "inbox" or local_time < trial.END


def candidates(policy, arm):
    for i, case in enumerate(trial.CASES, 1):
        if case.group not in ("original", "renamed", "no_sale", "false_sale"):
            continue
        row = trial.timeline(i, case, arm, policy)[0]
        if row["sent_at_utc"]:
            start = trial.FIRST + timedelta(minutes=i)
            ready = datetime.fromisoformat(row["sent_at_utc"]) - start
            correct = (
                row["observed_sku"] == row["sku"]
                and row["observed_total_krw"] == row["expected_total_krw"]
            )
            yield ready // timedelta(microseconds=1), case.eligible, correct


def score(events, transit_ms, offset_ms, rule):
    if rule not in RULES:
        raise ValueError("Unknown rule")
    offset = offset_ms * 1000
    good_rx = late_rx = good_ui = late_ui = lost = false_rx = false_ui = 0
    for ready, eligible, correct in events:
        received = send(rule, ready + offset)
        arrival = ready + transit_ms * 1000
        shown = received and display(rule, arrival + offset)
        if not eligible:
            false_rx += received
            false_ui += shown
            continue
        if arrival >= trial.END:
            late_rx += received
            late_ui += shown
        elif arrival >= 0 and correct:
            good_rx += received
            good_ui += shown
            lost += not shown
    return [good_rx, late_rx, good_ui, late_ui, lost, false_rx, false_ui]


def report():
    groups = {}
    for policy in trial.POLICIES:
        groups[policy] = {}
        for arm in "AB":
            events = list(candidates(policy, arm))
            groups[policy][arm] = [
                [delay, offset, rule, *score(events, delay, offset, rule)]
                for delay, offset, rule in product(TRANSITS, OFFSETS, RULES)
            ]
    return {
        "kind": "simulated delivery and immediate display with a shared deadline",
        "plan_sha256": sha256(PLAN.read_bytes()).hexdigest(),
        "eligible_per_arm": sum(
            c.group in ("original", "renamed") for c in trial.CASES
        ),
        "controls_per_arm": sum(not c.eligible for c in trial.CASES),
        "columns": list(COLUMNS),
        "policies": groups,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    doc = report()
    if args.write:
        OUT.write_text(json.dumps(doc, separators=(",", ":")) + "\n", encoding="utf-8")
    if json.loads(OUT.read_bytes()) != doc:
        raise SystemExit("Mismatched markup delivery results")
    print("Simulated receipt and display outcomes verified")


if __name__ == "__main__":
    main()
