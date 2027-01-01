"""Compare public price-drop pages offline using only integer seconds since start."""

import argparse
import json
import re
import sys
from bisect import bisect_left
from collections import Counter
from decimal import Decimal
from pathlib import Path

MAX_ROWS = 200_000
MAX_TIME = 366 * 86_400
MAX_BYTES = 8 + MAX_ROWS * 10
DEMO = (1,) * 20 + (12,) * 20 + (149,) + (150,) * 20 + (170,)


def read_csv(path, until):
    """Accept a bounded one-column subset of CSV, with no row data in errors."""
    if not path.is_file() or path.stat().st_size > MAX_BYTES:
        raise ValueError("Expected a local regular CSV within the size limit.")
    with path.open("rb") as f:
        raw = f.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("File too large.")
    lines = raw.replace(b"\r\n", b"\n").removesuffix(b"\n").split(b"\n")
    if lines[0] != b"second" or not 1 <= len(lines) - 1 <= MAX_ROWS:
        raise ValueError("Expected 'second' and 1 to 200000 data rows.")
    times = []
    for number, value in enumerate(lines[1:], 2):
        if not re.fullmatch(rb"0|[1-9][0-9]{0,7}", value):
            raise ValueError(f"Line {number} must contain one unsigned integer.")
        second = int(value)
        if second >= until:
            raise ValueError(f"Line {number} must be before --until.")
        if times and second < times[-1]:
            raise ValueError(f"Line {number} is out of order.")
        times.append(second)
    return times


def seconds(ms):
    return ms // 1000 if ms % 1000 == 0 else ms / 1000


def simulate(times, period, page, lag_ms, check_ms, until, rate, mode):
    """Use the tail at each tick. Cursor progress survives the end of a tick."""
    caps = {"one": 1, "drain": len(times), "budget": period * 1000 // lag_ms}
    cap = caps[mode]
    ticks = until // period
    tick = 1
    cursor = extra = skipped = busy_ticks = late = peak = 0
    delays = []
    while tick <= ticks and cursor < len(times):
        # Count empty requests in bulk. A drop at second t is public at t+1.
        tick = max(tick, times[cursor] // period + 1)
        if tick > ticks:
            break
        busy_ticks += 1
        start = tick * period
        tail = bisect_left(times, start, cursor)
        peak = max(peak, tail - cursor)
        stop = min(tail, cursor + cap * page)
        pages = (stop - cursor + page - 1) // page
        extra += pages - 1
        for index in range(cursor, stop):
            page_number = 1 + (index - cursor) // page
            finish = start * 1000 + page_number * lag_ms + check_ms
            late += finish > until * 1000
            delays.append(finish - times[index] * 1000)
        cursor = stop
        # Verification can overlap the next page. The transfer itself cannot.
        missed = (pages * lag_ms - 1) // (period * 1000)
        skipped += min(missed, ticks - tick)
        tick += missed + 1

    calls = ticks - skipped + extra
    unread = len(times) - cursor
    delays.sort()
    return {
        "calls": calls,
        "cost": format(rate * calls / 1000, "f"),
        "extraPages": extra,
        "emptyCalls": ticks - skipped - busy_ticks,
        "skippedTicks": skipped,
        "peakPending": peak,
        "unread": unread,
        "completesLater": late,
        "incomplete": unread + late,
        # Never hide an unread tail by reporting a percentile on the easy prefix.
        "p99": None if unread else seconds(delays[(99 * len(delays) - 1) // 100]),
        "max": None if unread else seconds(delays[-1]),
    }


class Parser(argparse.ArgumentParser):
    def error(self, message):
        # An accidentally supplied column or path should not leak into logs.
        raise ValueError("Invalid command. See --help for arguments and units.")


def integer(value, name, high):
    if not re.fullmatch("[1-9][0-9]{0,7}", value) or int(value) > high:
        raise ValueError(f"{name} must be a whole number from 1 through {high}.")
    return int(value)


def milliseconds(value, name):
    if not re.fullmatch(r"(0|[1-9][0-9]{0,4})(\.[0-9]{1,3})?", value):
        raise ValueError(f"{name} needs seconds with at most three decimal places.")
    return int(Decimal(value) * 1000)


def run(argv):
    parser = Parser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "source",
        nargs="?",
        default="demo",
        help="demo (default) or local CSV headed second",
    )
    parser.add_argument(
        "--period", default="150", help="whole seconds between reads, 1 to 86400 (150)"
    )
    parser.add_argument("--page", default="20", help="rows per page, 1 to 10000 (20)")
    parser.add_argument(
        "--roundtrip", default="5", help="seconds per page, 0.001 through period (5)"
    )
    parser.add_argument(
        "--check", default="5", help="seconds to check after reception, 0 to 86400 (5)"
    )
    parser.add_argument(
        "--until", default="900", help="whole seconds observed, at most 366 days (900)"
    )
    parser.add_argument(
        "--per-1000",
        default="0",
        help="price for 1000 list requests, up to six decimals (0)",
    )
    options = [arg.partition("=")[0] for arg in argv if arg.startswith("--")]
    if len(set(options)) != len(options):
        raise ValueError("Supply each option at most once.")
    args = parser.parse_args(argv)
    until = integer(args.until, "--until", MAX_TIME)
    period = integer(args.period, "--period", min(86400, until))
    page = integer(args.page, "--page", 10000)
    lag = milliseconds(args.roundtrip, "--roundtrip")
    check = milliseconds(args.check, "--check")
    if not 1 <= lag <= period * 1000 or check > 86400000:
        raise ValueError(
            "Require 0 < --roundtrip <= --period and 0 <= --check <= 86400."
        )
    if not re.fullmatch(r"(0|[1-9][0-9]{0,8})(\.[0-9]{1,6})?", args.per_1000):
        raise ValueError(
            "--per-1000 requires up to nine whole digits and six fractional digits."
        )
    rate = Decimal(args.per_1000)
    times = DEMO if args.source == "demo" else read_csv(Path(args.source), until)
    if times[-1] >= until:
        raise ValueError("Demo requires --until above 170.")
    windows = Counter(t // period for t in times)
    return {
        "drops": len(times),
        "period": period,
        "page": page,
        "roundtrip": seconds(lag),
        "check": seconds(check),
        "until": until,
        "per1000": format(rate, "f"),
        "peakPerPeriod": max(windows.values()),
        "periodsOverPage": sum(n > page for n in windows.values()),
        "budgetPages": period * 1000 // lag,
        "runs": {
            mode: simulate(times, period, page, lag, check, until, rate, mode)
            for mode in ("one", "drain", "budget")
        },
    }


def main():
    try:
        data = run(sys.argv[1:])
    except OSError:
        raise SystemExit("Cannot read local CSV.") from None
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    print(json.dumps(data, indent=2))


if __name__ == "__main__":
    main()
