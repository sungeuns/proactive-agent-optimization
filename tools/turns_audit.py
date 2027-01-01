"""Audit repeated, anonymized, one-shot price watches from offline evidence."""

import argparse
import json
from collections import Counter
from pathlib import Path

LIMIT = 1_048_576
MAX_ITEMS = 1024
REQUIRED = {"budget", "eligibility", "checks", "shown", "uncertain"}
EXTRA = {"wrong", "late"}


def require(ok):
    if not ok:
        raise ValueError("Invalid anonymous event log")


def numbers(values, cap):
    require(type(values) is list and len(values) <= MAX_ITEMS)
    require(all(type(n) is int and 1 <= n <= cap for n in values))
    return Counter(values)


def audit(data):
    """Score only confirmed displays with a qualifying personal check in this event."""
    require(type(data) is dict and set(data) == {"owners", "events"})
    owners, events = data["owners"], data["events"]
    numbers(owners, 128)
    n = len(owners)
    require(1 <= n <= 128 and type(events) is list and 1 <= len(events) <= 64)
    eligible, reached, withdrawn = set(), set(), set()
    seen, skips, flags = Counter(), Counter(), Counter()
    issues, cells = [], [[] for _ in owners]
    checks = first = unknown = uncertain = 0

    def note(k, i, issue, count):
        if count:
            flags[issue] += count
            issues.append([k, i, issue, count])

    for k, event in enumerate(events, 1):
        require(type(event) is dict and REQUIRED <= set(event) <= REQUIRED | EXTRA)
        budget, row = event["budget"], event["eligibility"]
        require(type(budget) is int and 0 <= budget <= MAX_ITEMS)
        require(type(row) is str and len(row) == n and set(row) <= set("YN?R"))
        checked, shown, pending, wrong, late = (
            numbers(event.get(field, []), n)
            for field in ("checks", "shown", "uncertain", "wrong", "late")
        )
        spent = len(event["checks"])
        checks += spent
        note(k, 0, "over_budget", max(0, spent - budget))
        for i, state in enumerate(row, 1):
            require(i not in withdrawn or state == "R")
            if state == "R":
                withdrawn.add(i)
            ended = i in reached
            c, good, unsure = checked[i], shown[i], pending[i]
            displayed = good + wrong[i] + late[i]
            uncertain += unsure
            note(k, i, "repeat_check", max(0, c - 1))
            note(k, i, "closed_check", c if ended else 0)
            note(k, i, "revoked_check", c if state == "R" else 0)
            note(k, i, "duplicate", max(0, displayed - int(not seen[i])))
            note(k, i, "revoked_display", displayed if state == "R" else 0)
            note(k, i, "ineligible_display", displayed if state == "N" else 0)
            note(k, i, "unchecked_display", displayed if not c else 0)
            note(k, i, "unverified_display", displayed if state == "?" else 0)
            note(k, i, "wrong", wrong[i])
            note(k, i, "late", late[i])
            seen[i] += displayed

            if state == "R":
                cell = "revoked"
            elif ended:
                cell = "closed"
            elif state == "?":
                cell = "unknown"
                unknown += 1
            elif state == "N":
                cell = "declined" if c else "idle"
            else:
                if not c:
                    cell = "skip"
                    skips[i] += 1
                elif good:
                    cell = "hit"
                    first += int(i not in eligible)
                    reached.add(i)
                elif unsure:
                    cell = "uncertain"
                else:
                    cell = "miss"
                eligible.add(i)
            cells[i - 1].append(cell)
    missing = sorted(eligible - reached)
    return {
        "eligible_watches": len(eligible),
        "reached_watches": len(reached),
        "first_hits": first,
        "eligible_owners": len({owners[i - 1] for i in eligible}),
        "reached_owners": len({owners[i - 1] for i in reached}),
        "checks": checks,
        "skipped": sum(skips.values()),
        "unknown": unknown,
        "uncertain": uncertain,
        "unresolved": missing,
        "repeated_skips": [i for i in missing if skips[i] >= 2],
        "flags": dict(flags),
        "issues": issues,
        "cells": cells,
    }


def unique(pairs):
    row = dict(pairs)
    require(len(row) == len(pairs))
    return row


def parse(raw):
    require(len(raw) <= LIMIT)
    return audit(json.loads(raw.decode("utf-8"), object_pairs_hook=unique))


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("log", type=Path)
    args = cli.parse_args()
    try:
        with args.log.open("rb") as f:
            report = parse(f.read(LIMIT + 1))
    except (ValueError, RecursionError, OSError):
        cli.error("Check anonymous input against examples/turns/fifo.json.")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
