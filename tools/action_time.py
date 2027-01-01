"""Check time to act using local, synthetic repricing notices. No timers or I/O beyond inputs."""

import argparse
import json
from pathlib import Path

from . import perks, resend


def evaluate(local, messages, at, known_revision, lead, latency):
    limit = 30 * 86400
    for value, low, high in (
        (known_revision, 1, 999999999),
        (lead, 0, limit),
        (latency, 1, limit),
    ):
        resend.require(type(value) is int and low <= value <= high)
    out = {"armed": False, "sent": 0}
    decision = resend.plan(local, at, messages)
    if "revision" not in decision:
        return {**out, "status": decision["status"]}
    if decision["revision"] != known_revision:
        return {**out, "status": "verify_revision"}
    if decision["status"] != "check_cart":
        return {**out, "status": decision["status"]}
    _, _, doc = resend.choose(messages)
    end = min(perks.stamp(local["approval"]["expires"]), perks.stamp(doc["until"]))
    slack = end - perks.stamp(at) - latency - max(lead, 1)
    if slack < 0:
        return {**out, "status": "too_short"}
    return {
        **out,
        "status": "check_cart",
        "last_start_in_seconds": slack,
        "estimated_krw": decision["candidates"][0]["estimate"],
    }


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    cli.add_argument("local", type=Path)
    cli.add_argument("notices", type=Path, nargs="+")
    cli.add_argument("--at", required=True)
    cli.add_argument("--known-revision", required=True, type=int)
    cli.add_argument("--lead", required=True, type=int)
    cli.add_argument("--latency", required=True, type=int)
    args = cli.parse_args()
    try:
        resend.require(1 <= len(args.notices) <= 64)
        local = perks.read(args.local)
        messages = [resend.read_notice(p) for p in args.notices]
        print(
            json.dumps(
                evaluate(
                    local,
                    messages,
                    args.at,
                    args.known_revision,
                    args.lead,
                    args.latency,
                )
            )
        )
    except (ValueError, OSError, RecursionError, OverflowError):
        cli.error(
            "Check approved example, time bounds and consistent campaign revisions."
        )


if __name__ == "__main__":
    main()
