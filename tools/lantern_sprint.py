"""Count lower-priced zones from a complete offline Route log. No live decisions."""

import argparse
import sys
from pathlib import Path

if __package__:
    from . import lantern_route as route
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import lantern_route as route


def counts(stream):
    """Do not log, persist or echo identifiers. Validate the entire file first."""
    previous = None
    last = 0
    result = []
    remaining = 64 * 1024 * 1024
    while line := stream.readline(32768):
        remaining -= len(line)
        route.check(remaining >= 0 and len(line) < 32768 and line.endswith(b"\n"))
        route.check(len(result) < 10000)
        packet = route.tap.peak.decode(line)
        route.fields(packet, "profile seq state at expires receipts")
        route.check(packet["seq"] == len(result) + 1)
        route.check(type(packet["at"]) is int and packet["at"] >= last)
        rows = packet["receipts"]
        route.check(type(rows) is list and len(rows) <= 12)
        # The earliest possible historic issue time. This cannot establish actual
        # delivery time, merchant authenticity, or current availability.
        earliest = max([packet["at"], *(row["end"] for row in rows)])
        route.verify(previous, packet, earliest)
        result.append(len(rows))
        last = earliest
        previous = packet["state"]
    route.check(result)
    return result


def estimate(events):
    route.check(
        type(events) is list
        and 0 < len(events) <= 10000
        and all(type(n) is int and 0 <= n <= 12 for n in events)
    )
    zones = sum(events)
    drops = sum(n > 0 for n in events)
    reads = len(events) + drops
    return {
        "events": len(events),
        "drops": drops,
        "adds": [zones, drops],
        "calls": [3 * zones, zones + 2 * drops],
        "boots": [reads + zones, reads],
        "tenfold_adds": drops > 0 and zones >= 10 * drops,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--counts", action="store_true", help="Print only the calculator input."
    )
    args = parser.parse_args()
    try:
        events = counts(sys.stdin.buffer)
        if args.counts:
            print(",".join(map(str, events)))
        else:
            print(route.encode(estimate(events)).decode("ascii"))
    except (*route.FAILURES, TypeError, KeyError, IndexError, OverflowError):
        parser.error("Expected one complete, ordered offline Route history.")


if __name__ == "__main__":
    main()
