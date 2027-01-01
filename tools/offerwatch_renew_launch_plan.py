"""Offline single-sale opportunity model. Never changes a real store schedule."""

import json
import re
import sys

from . import offerwatch_renew_bulletin as api

LIMITS = {"--seconds": (30, 3600), "--lead": (0, 86400), "--duration": (3, 3600)}
USAGE = "timing [--seconds 30..3600] --lead 0..86400 --duration 3..3600"
START = 1_800_000_000
RESERVE = 1


def replay(seconds, lead, duration):
    """Enumerate the last pre-sale read of every whole-second phase."""
    for key, value in (
        ("--seconds", seconds),
        ("--lead", lead),
        ("--duration", duration),
    ):
        low, high = LIMITS[key]
        if type(value) is not int or not low <= value <= high:
            raise ValueError
    usable = duration - RESERVE
    deadline = START + usable
    end = START + duration
    fixed = informed = heard = advanced = extra = delayed = failed = 0
    for phase in range(seconds):
        sent = START + phase - seconds
        told = sent >= START - lead
        heard += told
        page = api.Page(sent, {}, START if told else None, False)
        normal = api.next_read(page._replace(next=None), sent, sent, seconds)
        due = api.next_read(page, sent, sent, seconds)
        if not START <= due <= normal:
            raise ValueError("unexpected pre-sale wake")
        fixed += normal < deadline
        informed += due < deadline
        advanced += due < normal
        # One enrolled item. A timely read ends its watch. Count the first
        # in-sale read, including late reads. Earlier reads are common.
        extra += due < end <= normal
        delayed += due + 1 < deadline
        # First transient failure waits a normal interval in Bulletin.run.
        retry = due + seconds if due < normal else normal
        failed += retry < deadline
    expected_fixed = min(seconds, usable)
    expected_informed = min(seconds, expected_fixed + lead)
    if (fixed, informed) != (expected_fixed, expected_informed):
        raise ValueError("the phase model and scheduler disagree")
    return {
        "scope": "Single sale and pre-enrolled watch. Uniform phases and zero latency. Delivery is unmeasured.",
        "seconds": seconds,
        "duration": duration,
        "lead": lead,
        "strict_reserve_seconds": RESERVE,
        "minimum_lead_for_full_ideal_coverage": seconds - expected_fixed,
        "minimum_lead_with_one_second_processing": max(0, seconds - usable + 1),
        "uniform_phase_theory_pct": {
            "fixed": round(100 * expected_fixed / seconds, 4),
            "announced": round(100 * expected_informed / seconds, 4),
        },
        "whole_second_replay": {
            "phases": seconds,
            "heard_before_start": heard,
            "fixed": fixed,
            "announced": informed,
            "gained": informed - fixed,
            "missed": seconds - informed,
            "reads_pulled_forward": advanced,
            "extra_reads_before_end": extra,
        },
        "stress_opportunities": {
            "no_advance_notice_seen": fixed,
            "one_second_processing_after_start_read": delayed,
            "each_pulled_forward_read_fails_once": failed,
        },
    }


def parse(args):
    if len(args) not in (4, 6):
        raise ValueError
    options = {}
    for key, text in zip(args[::2], args[1::2]):
        if (
            key not in LIMITS
            or key in options
            or not re.fullmatch(r"0|[1-9][0-9]{0,4}", text)
        ):
            raise ValueError
        options[key] = int(text)
    if not {"--duration", "--lead"} <= options.keys():
        raise ValueError
    return replay(
        options.get("--seconds", 300), options["--lead"], options["--duration"]
    )


def main(args):
    if args in (["--help"], ["-h"]):
        print(USAGE)
        print(
            "Ideal opportunities before end minus one second. Zero latency, no delivery guarantee."
        )
        return 0
    try:
        result = parse(args)
    except ValueError:
        print(USAGE, file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
