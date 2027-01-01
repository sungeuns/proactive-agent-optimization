"""Measure review survival over real price clocks and specified wake schedules."""

import argparse
import itertools
from bisect import bisect_right
from pathlib import Path
from unittest.mock import patch

from tools.lantern_latch_pulse_gap_window_overlap_run import AGE, decode

from . import catch_totals as retail
from . import surprise_history as spot
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

FILE = ROOT / "results/measured/catch-carry-history.json"
PLAN = "95c8c47dd8fdf444f25060e940ccdda08c058b8005796d17362c1ad008be2d8d"
PIN = "c1df3a32a4fad1b1696840be0d3c2ef4ecbe15bf3709dc0645ec1429a5fd3ba0"
MONTHS = {
    "2024-08": (31, "75c90b06779b49bb8ff515fcf64593ec3326f4de758b493d083997ae9efe8a67"),
    "2024-09": (30, "817939ceafee2fc507c4e2448a7373d3619aaf6850d9ca451d4e477671620974"),
}
GRID = (0, 900, 300, 60)
FIELDS = ("trials", "live", "in_time", "adjacent", "replace", "visible", "carry")


# Each independently attributed entrance is reviewed once, not once per second.
# Sum the lengths for a uniformly chosen integer-second delay, never round.
def sources():
    need(
        AGE == 10800
        and digest((ROOT / "research/catch-carry-plan.ko.md").read_bytes()) == PLAN
    )
    marker = f'PIN = "{PIN}"'.encode()
    code = Path(__file__).read_bytes()
    need(code.count(marker) == 1)
    return retail.sources() | {
        "plan": PLAN,
        "replay": digest(code.replace(marker, b'PIN = ""')),
        "spot_reader": digest(Path(spot.__file__).read_bytes()),
        "spot_source": "https://github.com/ExpSecLab/aws-spot-price-history/tree/99042f7b01c979f36cc5cbbb07ed522952693cdd/prices/2024",
        "spot_credit": "Eric Pauley, AWS Spot Price History, CC BY 4.0. Selection, simulated publication and aggregate delay overlap.",
        "spot_files": {k: v[1] for k, v in MONTHS.items()},
    }


def outcome(times, prices, i, stop, delay, skip):
    """One adjacent entrance i (after registration at index 0). Last element is a sentinel.

    skip=-1 receives every update. Otherwise one missing publication per four
    with this residue. A first packet can never be lost. No missed packet
    immediately precedes another, so depth four suffices to bridge every gap.
    """
    start = times[i]
    end = min(start + delay, times[stop] - 1)
    # At t+1 the quote must still be valid. Bounds are exclusive for t.
    cutoff = min(end, times[i - 1] + AGE)
    live = max(0, end - start)
    valid = max(0, cutoff - start)
    k = i + int(i % 4 == skip)
    prev = i - 1 - int(i > 1 and (i - 1) % 4 == skip)
    adjacent = 0
    replace = 0
    visible4 = visible8 = carried = 0
    whole = k - prev == 1
    if prices[prev]:
        while k < stop and times[k] < cutoff:
            # Hold receipt k up to the next successful receipt. A later quote
            # is accepted only if it still equals the price on that receipt.
            nxt = min(stop, k + 1 + int((k + 1) % 4 == skip))
            left = times[k]
            right = min(times[nxt], cutoff)
            # A current price at slot j applies to checkout at t+1 precisely
            # when times[j]-1 <= t < times[j+1]-1.
            weight = max(0, min(right, times[k + 1] - 1) - left)
            if k + 1 < stop and prices[k + 1] == prices[k]:
                weight += max(
                    0, min(right, times[k + 2] - 1) - max(left, times[k + 1] - 1)
                )
            if (
                nxt < stop
                and nxt == k + 2
                and times[nxt] <= cutoff
                and prices[nxt] == prices[k]
            ):
                weight += 1
            need(0 <= weight <= right - left)
            if whole:
                adjacent += weight
            if k == i or k == i + 1 and i % 4 == skip:
                replace = weight
            if k - i + 1 < 4:
                visible4 += weight
            if k - i + 1 < 8:
                visible8 += weight
            carried += weight
            if nxt > k + 1:
                whole = False
            k = nxt
    need(
        0 <= adjacent <= carried <= valid <= live <= delay
        and replace <= visible4 <= visible8 <= carried
    )
    base = (delay, live, valid, adjacent)
    first = replace if i % 4 != skip and prev == i - 1 else 0
    return (
        base + (first, first, adjacent),
        base + (replace, visible4, carried),
        base + (replace, visible8, carried),
    )


class Panel:
    def __init__(self, delay):
        self.delay = delay
        self.entries = 0
        self.totals = [[[0] * len(FIELDS) for _ in range(3)] for phase in range(5)]

    def observe(self, times, prices, cap, end):
        """times are all genuine changes and any extra scheduled observations."""
        xs = [*times, end]
        for i in range(1, len(prices)):
            if prices[i - 1] <= cap or not 0 < prices[i] <= cap:
                continue
            self.entries += 1
            j = i + 1
            while j < len(prices) and 0 < prices[j] <= cap:
                j += 1
            for phase, policies in enumerate(self.totals):
                scores = outcome(xs, prices, i, j, self.delay, phase - 1)
                for x, row in zip(policies, scores, strict=True):
                    for col, n in enumerate(row):
                        x[col] += n

    def report(self, packets):
        def lanes(groups):
            return {
                str(depth): dict(
                    zip(FIELDS, map(sum, zip(*rows, strict=True)), strict=True)
                )
                for depth, rows in zip(
                    (2, 4, 8), zip(*groups, strict=True), strict=True
                )
            }

        return {
            "entries": self.entries,
            "publications": packets,
            "delay": self.delay,
            "all": lanes(self.totals[:1]),
            "loss": lanes(self.totals[1:]),
        }


def regular(w, period):
    if not period:
        return w.times, w.prices
    times = sorted(set(range(0, spot.DAY, period)).union(w.times))
    return times, [w.prices[bisect_right(w.times, t) - 1] for t in times]


def cloud(month):
    with patch.dict(spot.MONTHS, MONTHS):
        meta, days = spot.read(month)
    watch_days = meta["days"] * meta["enrolled_products"]
    banks = {pct: {period: Panel(3600) for period in GRID} for pct in (1, 5)}
    packets = {
        period: watch_days * (spot.DAY // period if period else 1) for period in GRID
    }
    for w in itertools.chain.from_iterable(days):
        for period in GRID:
            packets[period] += sum(period == 0 or t % period != 0 for t in w.times[1:])
        low = min(w.prices)
        for pct, modes in banks.items():
            cap = w.prices[0] * (100 - pct) // 100
            if low > cap:
                continue
            for period, bank in modes.items():
                bank.observe(*regular(w, period), cap, spot.DAY)
    return {
        "meta": meta,
        "watch_days": watch_days,
        "panels": {
            str(pct): {
                str(period): bank.report(packets[period])
                for period, bank in modes.items()
            }
            for pct, modes in banks.items()
        },
    }


def shop(year):
    _, shops = retail.load(year)
    panel = Panel(7200)
    times = tuple(range(0, 167 * 3600, 3600))
    n = 0
    for cap, raw in itertools.chain.from_iterable(shops):
        n += 1
        if max(raw) > cap:
            panel.observe(times, raw[1:], cap, 167 * 3600)
    return panel.report(n * len(times))


def run():
    return {
        "sources": sources(),
        "cloud": {m: cloud(m) for m in MONTHS},
        "retail": {str(year): shop(year) for year in retail.MEMBERS},
    }


def verify(p):
    for mode, k in (("all", 1), ("loss", 4)):
        rows = p[mode]
        for r in rows.values():
            need(r["trials"] == k * p["entries"] * p["delay"])
            need(
                0
                <= r["replace"]
                <= r["visible"]
                <= r["carry"]
                <= r["in_time"]
                <= r["live"]
                <= r["trials"]
            )
            need(r["adjacent"] <= r["carry"])
            if mode == "all":
                need(r["adjacent"] == r["carry"])
        need(rows["2"]["carry"] == rows["4"]["adjacent"])
        need(
            rows["4"]["carry"] == rows["8"]["carry"]
            and rows["4"]["visible"] <= rows["8"]["visible"]
        )


def check(doc):
    exact(doc["sources"], sources())
    for month in MONTHS:
        section = doc["cloud"][month]
        exact(section["meta"]["sha256"], MONTHS[month][1])
        for panels in section["panels"].values():
            need(len({p["entries"] for p in panels.values()}) == 1)
            for p in panels.values():
                verify(p)
    for year, n in (("2014", 1136), ("2015", 390)):
        p = doc["retail"][year]
        verify(p)
        need(p["entries"] == n)
    return doc


def read():
    raw = FILE.read_bytes()
    doc = decode(raw)
    need(digest(raw) == PIN and canonical(doc) == raw)
    return check(doc)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--replay", action="store_true")
    args = cli.parse_args()
    doc = read()
    if args.replay:
        exact(check(run()), doc)
    for month, p in doc["cloud"].items():
        print(month, p["meta"]["selected"], p["panels"]["1"]["300"]["loss"]["4"])
