"""Replay private wake rules over the archived French diesel update clock."""

import argparse
import hashlib
import json
import re
from bisect import bisect_left, bisect_right
from collections import Counter
from datetime import date, datetime
from pathlib import Path
from typing import NamedTuple
from xml.etree import ElementTree
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT / "artifacts/station-prices/2025.zip"
DIGEST = "383379223bd43f9d28626e203b53fc01bb248e8f85dfe88e2bdd9830231345ad"
REPORT = ROOT / "results/station-history.json"
DAY = 86400
WEEK = 7 * DAY
ORIGIN = date(2025, 1, 1)
BLOCKS = [
    (date(2025, month, day) - ORIGIN).days * DAY
    for month, day in ((1, 6), (4, 7), (7, 7), (11, 3))
]
DELAY = 15


def instant(value):
    # The archive uses wall-clock labels without offsets. Our weeks contain
    # no clock transitions. Do not apply the host's local time zone.
    if not re.fullmatch(r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d", value, re.ASCII):
        raise ValueError("unexpected time spelling")
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is not None or stamp.microsecond:
        raise ValueError("unexpected time convention")
    return (
        (stamp.date() - ORIGIN).days * DAY
        + stamp.hour * 3600
        + stamp.minute * 60
        + stamp.second
    )


def amount(value):
    """EUR/litre with up to 3 decimal places → whole euro cents for ten litres."""
    if not re.fullmatch(r"\d+(?:\.\d{1,3})?", value, re.ASCII):
        raise ValueError("unexpected fuel price precision")
    whole, _, fraction = value.partition(".")
    return int(whole) * 1000 + int(fraction.ljust(3, "0"))


class Week(NamedTuple):
    times: tuple
    totals: tuple
    ceiling: int
    first: int | None

    def current(self, t):
        return self.totals[bisect_right(self.times, t) - 1]


def trace(station):
    quotes = {}
    outages = Counter()
    for p in station.findall('./prix[@id="1"]'):
        if p.get("nom") != "Gazole":
            raise ValueError("unexpected fuel")
        t, cost = instant(p.attrib["maj"]), amount(p.attrib["valeur"])
        if quotes.setdefault(t, cost) != cost:
            raise ValueError("two prices at one instant")
    if not quotes:
        return None
    for row in station.findall('./rupture[@id="1"]') + station.findall("fermeture"):
        if not row.attrib:
            continue  # Empty closure marker on stations without a dated closure.
        start = instant(row.attrib["debut"])
        outages[start] += 1
        if row.get("fin"):
            end = instant(row.get("fin"))
            if end <= start:
                raise ValueError("bad outage")
            outages[end] -= 1
    changed, totals = [], []
    unavailable, last = 0, None
    for t in sorted(quotes.keys() | outages.keys()):
        unavailable += outages[t]
        last = quotes.get(t, last)
        cost = None if unavailable or not last else last
        if not totals or totals[-1] != cost:
            changed.append(t)
            totals.append(cost)
    return sorted(quotes), changed, totals


def window(data, start):
    stamps, changed, totals = data
    i, j = bisect_right(changed, start), bisect_left(changed, start + WEEK)
    if not i or not totals[i - 1]:
        return None
    if bisect_right(stamps, start) == bisect_left(stamps, start - WEEK):
        return None
    ceiling = totals[i - 1] - 20
    times = (0, *(t - start for t in changed[i:j]))
    prices = tuple(totals[i - 1 : j])
    first = next(
        (t for t, p in zip(times, prices, strict=True) if p and p <= ceiling), None
    )
    return Week(times, prices, ceiling, first)


def load(path=ARCHIVE):
    if (
        path.stat().st_size != 31747153
        or hashlib.sha256(path.read_bytes()).hexdigest() != DIGEST
    ):
        raise ValueError("Archive differs from the pinned 2025 file")
    stats = Counter()
    ids = set()
    panels = [[] for _ in BLOCKS]
    with ZipFile(path) as z, z.open("PrixCarburants_annuel_2025.xml") as raw:
        for _, station in ElementTree.iterparse(raw):
            if station.tag != "pdv":
                continue
            if station.attrib["id"] in ids:
                raise ValueError("station repeated")
            ids.add(station.attrib["id"])
            stats["stations"] += 1
            if station.find('./horaires[@automate-24-24="1"]') is not None:
                stats["automatic"] += 1
                data = trace(station)
                if data:
                    stats["diesel"] += 1
                    stats["distinct_updates"] += len(data[0])
                    for start, panel in zip(BLOCKS, panels, strict=True):
                        for k in range(4):
                            w = window(data, start + k * WEEK)
                            if w is not None:
                                panel.append(w)
            station.clear()
    return stats, panels


class Outcome(NamedTuple):
    correct: bool
    timely: bool
    incorrect: bool
    reads: int


def checks(w, method, budget, hour, lag):
    if method == "fixed":
        days = range(7) if budget == 7 else (1, 4)
        for day in days:
            yield day * DAY + hour * 3600
        return
    if method not in ("any", "cut", "amount"):
        raise ValueError("bad method")
    for i in range(1, len(w.times)):
        old, new = w.totals[i - 1 : i + 1]
        if (
            method == "any"
            or (method == "cut" and new is not None and (old is None or new < old))
            or (method == "amount" and new is not None and new <= w.ceiling)
        ):
            yield w.times[i] + lag


def run(w, method, budget=7, hour=12, lag=600, delay=DELAY):
    if budget not in (2, 7) or not 0 <= hour < 24 or min(lag, delay) < 0:
        raise ValueError("bad clock")
    reads = 0
    for at in checks(w, method, budget, hour, lag):
        if reads >= budget or at + delay >= WEEK:
            break
        reads += 1
        price = w.current(at)
        if price is None or price > w.ceiling:
            continue
        display = at + delay
        exact = w.current(display) == price
        return Outcome(exact, exact and display - w.first < 900, not exact, reads)
    return Outcome(False, False, False, reads)


def counts(panel, method, baseline, **options):
    outcomes = [run(w, method, **options) for w in panel]
    return {
        "correct": sum(r.correct for r in outcomes),
        "timely": sum(r.timely for r in outcomes),
        "incorrect": sum(r.incorrect for r in outcomes),
        "reads": sum(r.reads for r in outcomes),
        "gained": sum(
            r.correct and not b.correct for r, b in zip(outcomes, baseline, strict=True)
        ),
        "lost": sum(
            not r.correct and b.correct for r, b in zip(outcomes, baseline, strict=True)
        ),
    }


def report():
    stats, (train, *holdouts) = load()
    hours = [sum(run(w, "fixed", hour=h).correct for w in train) for h in range(24)]
    best = hours.index(max(hours))
    panel = [w for block in holdouts for w in block]
    results = {}
    for cap in (7, 2):
        baseline = [run(w, "fixed", hour=best, budget=cap) for w in panel]
        results[str(cap)] = {
            "trained": counts(panel, "fixed", baseline, budget=cap, hour=best),
            "noon": counts(panel, "fixed", baseline, budget=cap, hour=12),
            **{
                method: counts(panel, method, baseline, budget=cap)
                for method in ("any", "cut", "amount")
            },
        }
    sensitivity = {}
    for lag in (0, 60, 600, 1800, 21600):
        baseline = [run(w, "any", budget=7, lag=lag) for w in panel]
        sensitivity[str(lag)] = {
            m: counts(panel, m, baseline, budget=7, lag=lag)
            for m in ("any", "cut", "amount")
        }
    by_block = []
    for group in holdouts:
        baseline = [run(w, "fixed", hour=best) for w in group]
        by_block.append(
            {
                "watches": len(group),
                "eligible": sum(w.first is not None for w in group),
                "trained": sum(b.correct for b in baseline),
                "amount": counts(group, "amount", baseline),
            }
        )
    return {
        "archive_sha256": DIGEST,
        "simulated_notifications": True,
        "sample": stats,
        "training": {"watches": len(train), "hour": best, "correct_by_hour": hours},
        "heldout": {
            "watches": len(panel),
            "eligible": sum(w.first is not None for w in panel),
            "material_changes": sum(len(w.times) - 1 for w in panel),
            "opportunities_under_hour": sum(
                w.first is not None
                and next(
                    (
                        t
                        for t, p in zip(w.times, w.totals, strict=True)
                        if t > w.first and (p is None or p > w.ceiling)
                    ),
                    WEEK,
                )
                - w.first
                < 3600
                for w in panel
            ),
            "blocks": by_block,
            "by_budget_vs_trained": results,
            "by_lag_vs_any": sensitivity,
        },
    }


if __name__ == "__main__":
    args = argparse.ArgumentParser(description=__doc__)
    action = args.add_mutually_exclusive_group(required=True)
    action.add_argument("--check", action="store_true")
    action.add_argument("--save", action="store_true")
    opts = args.parse_args()
    data = report()
    content = json.dumps(data, sort_keys=True, indent=2) + "\n"
    if opts.save:
        REPORT.write_text(content, encoding="utf-8")
    elif content != REPORT.read_text(encoding="utf-8"):
        raise SystemExit("Change in station history results")
    print(
        data["sample"],
        data["training"]["hour"],
        data["heldout"]["by_budget_vs_trained"],
    )
