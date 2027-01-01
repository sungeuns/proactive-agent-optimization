"""Test the unchanged publisher and timing policies on two earlier French years."""

import argparse
import hashlib
import json
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timedelta, timezone
from multiprocessing import get_context

from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_early as early
from . import lantern_latch_pulse_gap_events as events

field, base, source = events.field, events.base, events.source
STEM = field.STEM + "-years"
PLAN = source.ROOT / "research" / (STEM + "-plan.ko.md")
FILE = source.ROOT / "results/measured" / (STEM + ".json")
PLAN_SHA = "8be6edb09c498952f4eb8aeb38648ea82828e58e078828b38ef3352f3bfd2d0f"
PIN = "bc96e0ef7124638f9b1ffcfc42dd7b6cd9bf16a354ce02fe0b943c525026cdbe"
YEARS = {
    "2019": "376d5d84ade4ab3414b15aa1e2add5f8ea111a4d3b94373054559247729f1e21",
    "2022": "8e800c702d46a54f3e2d81534180ae24f70bd92b095cbf8c2be8bca22a4a0da8",
}
CREDIT = events.CREDIT | {
    "archives": {
        k: {"url": "https://donnees.roulez-eco.fr/opendata/annee/" + k, "sha256": v}
        for k, v in YEARS.items()
    },
    "changes": "Mapped 2019 integer quotes directly and 2022 euro quotes times 1000 to simulated price units. French diesel history, hypothetical thresholds. No actual sales or alerts.",
}


def normalize(year, prices):
    require(year in YEARS and len(prices) > 0)
    if year == "2019":
        # The common reader multiplies every archive value by 1000. Undo
        # that step for the old three- or four-digit integer file.
        require(all(p % 1000 == 0 and 100_000 <= p < 10_000_000 for p in prices))
        return [p // 1000 for p in prices]
    return prices


def panel(year):
    start = datetime(int(year), 4, 14, tzinfo=timezone(timedelta(hours=2)))
    support = dict.fromkeys(field.SUPPORT, 0)
    stats = dict.fromkeys(events.FIELDS, 0)
    timing = early.blank()
    group = []
    for times, raw in field.histories(year, YEARS[year], support):
        prices = normalize(year, raw)
        require(prices[0] > 20)
        for week in range(24):
            path = events.week(times, prices, base.START + week * source.WEEK)
            early.score(timing, path, prices[0] - 20, week)
        group.append((times, prices))
        if len(group) == 100:
            events.batch(stats, group, start)
            group = []
    if group:
        events.batch(stats, group, start)
    return {
        "stations": support["selected"],
        "support": support,
        "events": stats,
        "rows": {"20": timing},
    }


def check(doc):
    require(set(doc) == {"plan", "reference", "credit", "panels"})
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == doc["plan"] == PLAN_SHA)
    require(doc["reference"] == [events.PIN, early.PIN])
    require(doc["credit"] == CREDIT and doc["panels"].keys() == YEARS.keys())
    for data in doc["panels"].values():
        require(set(data) == {"stations", "support", "events", "rows"})
        base.counts(data["support"], field.SUPPORT)
        stats = data["events"]
        base.counts(stats, events.FIELDS)
        n = stats["stations"]
        require(n == data["stations"] == data["support"]["selected"] and n > 0)
        require(
            stats["catalogs"] == (n + 99) // 100
            and stats["weeks"] == 24 * stats["catalogs"]
        )
        require(
            stats["visits"] == 24 * n and stats["wrong"] == stats["duplicates"] == 0
        )
        require(
            stats["found"]
            == stats["reachable"]
            == stats["episodes"] - stats["unreachable"]
        )
        require(
            stats["direct"]
            <= stats["daily"]
            == stats["found"] - stats["missed_intraday"]
        )
        require(stats["direct"] <= stats["regular"] <= stats["found"])
        require(stats["event_rows"] == stats["edits"] + stats["visits"])
        require(stats["daily_rows"] == stats["visits"] * 7)
        require(stats["full_rows"] >= stats["visits"])
        for k in events.COSTS:
            require(0 < stats[k] <= stats[k + "_raw"])
        require(set(data["rows"]) == {"20"})
        early.validate_row(data["rows"]["20"], stats, stats, 20)


def measure():
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == PLAN_SHA)
    with ProcessPoolExecutor(max_workers=2, mp_context=get_context("spawn")) as pool:
        panels = dict(zip(YEARS, pool.map(panel, YEARS), strict=True))
    doc = {
        "plan": PLAN_SHA,
        "credit": CREDIT,
        "reference": [events.PIN, early.PIN],
        "panels": panels,
    }
    check(doc)
    return doc


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    require(hashlib.sha256(raw).hexdigest() == PIN and raw == base.canonical(doc))
    check(doc)
    return doc


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--measure", action="store_true")
    modes.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.measure:
        body = base.canonical(measure())
        require(FILE.resolve() == FILE)
        with FILE.open("xb") as out:
            out.write(body)
        print(hashlib.sha256(body).hexdigest())
    else:
        data = read()
        if args.replay:
            require(measure() == data)
        for year in YEARS:
            row = data["panels"][year]["events"]
            print(year, row["episodes"], row["reachable"], row["daily"], row["found"])
