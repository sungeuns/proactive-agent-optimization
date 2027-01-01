"""Replay ordered merchant snapshots locally. No device updates or notifications."""

import argparse
import sys
from pathlib import Path

from . import lantern_latch_pulse as p
from . import lantern_latch_pulse_cli as cli

LIMITS = (1, 2, 4, 8, 32)
UNKNOWN = -1


class Peaks:
    """Keep recent strict suffix maxima for one SKU without knowing its cap."""

    def __init__(self, limit):
        p.need(type(limit) is int and limit in LIMITS)
        self.limit = limit
        self.cut = 0
        self.pairs = []

    def push(self, price, t):
        p.f.positive(price)
        p.need(type(t) is int and t == (self.pairs[-1][1] + 1 if self.pairs else 1))
        # Any cap exceeded by the discarded price is exceeded again now.
        while self.pairs and price >= self.pairs[-1][0]:
            self.pairs.pop()
        self.pairs.append((price, t))
        if len(self.pairs) > self.limit:
            _, self.cut = self.pairs.pop(0)

    def query(self, cap, anchor):
        p.f.positive(cap)
        p.need(self.pairs and type(anchor) is int and 1 <= anchor <= self.pairs[-1][1])
        if self.pairs[-1][0] > cap:
            return None
        for price, at in reversed(self.pairs):
            if at < anchor:
                break
            if price > cap:
                # An older cut cannot hide a later crossing.
                return at + 1
        return UNKNOWN if self.cut >= anchor else None


def audit(raws, caps, after, limit=32):
    """An observation number is a position in the ordered input, never a wall time."""
    p.totals(caps)
    p.need(type(after) is int and after > 0)
    last = count = 0
    tracks = {}
    baseline = {}
    for count, raw in enumerate(raws, 1):
        sheet = p.importer.read(raw)
        p.need(sheet["at"] > last)
        last = sheet["at"]
        items = sheet["items"]
        prices = {key: unit + fee for key, (unit, fee, _) in items.items()}
        identity = p.digest({key: item[2] for key, item in items.items()})
        if count == 1:
            p.need(caps.keys() <= prices.keys())
            first = identity
            tracks = {key: Peaks(limit) for key in items}
        p.need(first == identity and prices.keys() == tracks.keys())
        for key, price in prices.items():
            tracks[key].push(price, count)
        if count == after:
            baseline = prices
    p.need(after < count)
    answers = {k: tracks[k].query(cap, after) for k, cap in caps.items()}
    return {
        "observations": count,
        "after": after,
        "limit": limit,
        "starts": {k: t for k, t in answers.items() if t not in (None, UNKNOWN)},
        "unknown": sorted(k for k, t in answers.items() if t == UNKNOWN),
        "current_only": sorted(
            k for k, cap in caps.items() if baseline[k] > cap >= prices[k]
        ),
        "may_display": False,
        "sent": False,
    }


def inputs(paths):
    for path in paths:
        p.need(path.is_file())
        with path.open("rb") as stream:
            yield stream.read(p.importer.LIMIT + 1)


def main():
    parser = argparse.ArgumentParser(description=__doc__, prog=sys.argv[0] + " audit")
    parser.add_argument("budgets", type=Path)
    parser.add_argument(
        "files", nargs="+", type=Path, help="Complete CSV/TSV files, oldest first"
    )
    parser.add_argument(
        "--after", required=True, type=int, help="Last observed file, numbered from 1"
    )
    parser.add_argument("--pairs", choices=LIMITS, type=int, default=32)
    args = parser.parse_args(sys.argv[2:])
    try:
        report = audit(
            inputs(args.files), cli.budgets(args.budgets), args.after, args.pairs
        )
        print(p.encode(report).decode("ascii"))
    except (
        OSError,
        ValueError,
        IndexError,
        TypeError,
        KeyError,
        OverflowError,
        RecursionError,
    ):
        parser.error(
            "Hold. Check the file order, complete product identities, budgets and last observed number."
        )
