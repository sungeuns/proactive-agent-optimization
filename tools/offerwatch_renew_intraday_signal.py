"""Offline one-item intraday replay. Signals carry totals, never private limits."""

import argparse
import json
import re
import sys
from pathlib import Path

MODES = {"all": 0, "low": 1, "two": 2, "three": 3}
MAX = 999999999
LIMIT = 2048


def need(ok):
    if not ok:
        raise ValueError("Check hourly totals, order and start slot")


def price(x):
    return type(x) is int and 1 <= x <= MAX


def parse(raw):
    need(type(raw) is bytes and 0 < len(raw) <= LIMIT)
    lines = raw.decode("utf-8-sig").replace("\r\n", "\n").removesuffix("\n").split("\n")
    need(2 <= len(lines) <= 25 and lines[0] == "hour,total_krw")
    values = []
    for i, line in enumerate(lines[1:]):
        stamp, amount = line.split(",")
        need(stamp == str(i))
        need(not amount or re.fullmatch("[1-9][0-9]{0,8}", amount))
        values.append(int(amount) if amount else None)
    return values


class Publisher:
    """A private stream starts empty. No calls to the receiver or a future slot."""

    def __init__(self, mode):
        need(mode in MODES)
        self.depth = MODES[mode]
        self.repeat = 0
        self.previous = None
        self.best = None

    def step(self, total):
        need(total is None or price(total))
        if total is None:
            self.previous = None
            self.repeat = 0
            return False, "missing"
        self.repeat = self.repeat + 1 if self.previous == total else 1
        self.previous = total
        lower = self.best is None or total < self.best
        if self.repeat != 1:
            result = False, "unchanged"
        elif not self.depth:
            result = True, "changed"
        elif not lower:
            result = False, "not_lower"
        else:
            result = True, "no_floor" if self.best is None else "lower"
        if lower and self.repeat == self.depth:
            self.best = total
        return result


class Device:
    """Recheck using a separate simulated observation, including intermediate slots."""

    def __init__(self, limit, delay):
        need(price(limit) and type(delay) is int and 0 <= delay <= 2)
        self.limit = limit
        self.delay = delay
        self.pending = None
        self.confirmed = None

    def step(self, hour, total, signal):
        if self.confirmed is not None:
            return "done"
        changed = self.pending is not None and self.pending[1] != total
        if changed:
            self.pending = None
        if signal and total is not None and total <= self.limit:
            self.pending = (hour, total)
        if self.pending:
            start, amount = self.pending
            if hour == start + self.delay:
                self.confirmed = {"from": start, "at": hour, "total_krw": amount}
                self.pending = None
                return "confirmed"
            return "replaced" if changed else "pending"
        if changed:
            return "cancelled"
        if signal and total is not None:
            return "over_limit"
        return "idle"


def replay(values, limit, mode="two", delay=1, start=0):
    need(type(start) is int and 0 <= start < len(values) <= 24)
    pub = Publisher(mode)
    device = Device(limit, delay)
    rows = []
    for hour in range(start, len(values)):
        total = values[hour]
        signal, reason = pub.step(total)
        state = device.step(hour, total, signal)
        rows.append(
            {
                "hour": hour,
                "total_krw": total,
                "signal": signal,
                "reason": reason,
                "floorAfter": pub.best,
                "device": state,
            }
        )
    return {
        "mode": mode,
        "start": start,
        "delay": delay,
        "rows": rows,
        "signals": sum(x["signal"] for x in rows),
        "confirmed": device.confirmed,
        "pending": device.pending is not None,
        "sent": 0,
        "orders": 0,
    }


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("file", help="hour,total_krw CSV for one day, or - for stdin")
    cli.add_argument("--limit", type=int, required=True)
    cli.add_argument("--mode", choices=MODES, default="two")
    cli.add_argument("--delay", type=int, choices=(0, 1, 2), default=1)
    cli.add_argument("--start", type=int, default=0)
    args = cli.parse_args()
    try:
        if args.file == "-":
            raw = sys.stdin.buffer.read(LIMIT + 1)
        else:
            with Path(args.file).open("rb") as stream:
                raw = stream.read(LIMIT + 1)
        output = replay(parse(raw), args.limit, args.mode, args.delay, args.start)
    except (ValueError, OSError):
        print('{"status":"hold","sent":0,"orders":0}', file=sys.stderr)
        return 2
    print(json.dumps(output, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
