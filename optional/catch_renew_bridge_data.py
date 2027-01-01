"""Compare consecutive current observations to a published preceding revision."""

import argparse
import json
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_handoff_data as archive
from .lantern_latch_pulse_http import ROOT, digest, need

PLAN = ROOT / "research/catch-renew-bridge-data-plan.ko.md"
OUT = ROOT / "results/measured/catch-renew-bridge-data.json"
PLAN_SHA = "116786d1f72bc66448db70b62063d33b87deb3a2624aefc9f27dcc21049b4f4d"
PIN = "b1b5f37d6dbd875bdd4401e58be447814e12ce16f2ff9d482af92876382262e3"
PERIODS = (300, 1800, 3600, 10800, 21600)
DELAY = 10


def sources():
    script = Path(__file__).read_bytes()
    mark = f'PIN = "{PIN}"'.encode()
    need(digest(PLAN.read_bytes()) == PLAN_SHA and script.count(mark) == 1)
    return {
        "script": digest(script.replace(mark, b'PIN = ""')),
        "plan": PLAN_SHA,
        "baseline": archive.PIN,
        "credit": archive.sources()["credit"]
        | {
            "changes": "First diesel cuts and adjacent price spans. Modeled hours, previous-revision availability and ten-second verification. Legacy integer quotes use 1000 units per euro."
        },
        "archives": archive.ARCHIVES,
    }


def phases(held, until_change, period):
    """d in 1..period. Previous query was at d - period or d - 2*period."""
    need(held > 0 and period > 0 and (until_change is None or until_change > 0))
    latest = (
        period
        if until_change is None
        else min(period, max(0, until_change - DELAY - 1))
    )

    def available(hops):
        return max(0, latest - max(0, hops * period - held))

    return available(1), available(2), latest, period - latest


def replay(year):
    price = archive.price
    original = price.watches
    periods = [Counter() for _ in PERIODS]

    def observe(data, y, local):
        _, times, values = data
        for i, limit in original(data, y, local):
            t = times[i]
            start = max(t - t % price.DAY, times[i - 1])
            need(t - start >= price.STABLE and values[i - 1] > limit >= values[i] > 0)
            span = times[i + 1] - t if i + 1 < len(times) else None
            for stats, p in zip(periods, PERIODS, strict=True):
                warm, gap, full, late = phases(t - start, span, p)
                stats["current"] += warm
                stats["oneMissed"] += gap
                stats["history"] += full
                stats["changed"] += late
                stats["helpedAtLeastOnce"] += full > warm
            yield i, limit

    with patch.object(price, "watches", observe):
        counts, _ = archive.tally(year)
    return {"counts": counts, "phaseTotals": periods}


def generate():
    with ProcessPoolExecutor(max_workers=3, mp_context=get_context("spawn")) as pool:
        years = dict(
            zip(archive.ARCHIVES, pool.map(replay, archive.ARCHIVES), strict=True)
        )
    total = [Counter() for _ in PERIODS]
    for yearly in years.values():
        for summary, row in zip(total, yearly["phaseTotals"], strict=True):
            summary.update(row)
    return archive.encode(
        {"sources": sources(), "periods": PERIODS, "years": years, "total": total}
    )


def validate(data):
    baseline = archive.verify(archive.OUT.read_bytes())
    need(data["sources"] == sources() and data["periods"] == list(PERIODS))
    need(set(data["years"]) == set(archive.ARCHIVES))
    totals = [Counter() for _ in PERIODS]
    for year, study in data["years"].items():
        need(study["counts"] == baseline["years"][year]["counts"])
        n = study["counts"]["first"]
        for p, s, combined in zip(PERIODS, study["phaseTotals"], totals, strict=True):
            need(all(type(x) is int and x >= 0 for x in s.values()))
            need(0 <= s["oneMissed"] <= s["current"] <= s["history"] <= p * n)
            need(s["changed"] + s["history"] == p * n)
            need(s["helpedAtLeastOnce"] <= n)
            if p <= archive.price.STABLE:
                need(s["current"] == s["history"])
            if p * 2 <= archive.price.STABLE:
                need(s["oneMissed"] == s["history"])
            combined.update(s)
    need(totals == data["total"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw", action="store_true")
    args = parser.parse_args()
    raw = OUT.read_bytes()
    need(digest(raw) == PIN)
    validate(json.loads(raw))
    if args.raw:
        need(generate() == raw)
    print("Bridge archive replay", digest(raw))


if __name__ == "__main__":
    main()
