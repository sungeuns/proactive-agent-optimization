"""Replay daily public price pools on eight years of local French diesel records."""

import argparse
import json
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from fractions import Fraction
from multiprocessing import get_context
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_handoff_data as archive
from .lantern_latch_pulse_http import ROOT, digest, need

OUT = ROOT / "results/measured/catch-renew-pool-data.json"
PIN = "abd6405e62a076ec71c321ab8c77eecb0d76770457d1e89a58c550df236af4a4"
DAY = archive.price.DAY
PERIOD = 60
DELAY = 10
REQUESTS = DAY // PERIOD
OVERHEAD = (32, 192, 512)
ROW = 64
STRATA = ("one", "2-9", "10-29", "30+")


def sources():
    raw = Path(__file__).read_bytes()
    mark = f'PIN = "{PIN}"'.encode()
    need(raw.count(mark) == 1)
    return {
        "script": digest(raw.replace(mark, b'PIN = ""')),
        "baseline": archive.PIN,
        "credit": archive.sources()["credit"]
        | {
            "changes": "Postal prefix diesel replay with modeled daily private watches, change sets, one-minute schedules and ten-second verification. Integer quotes through 2021 use 1000 units per euro."
        },
        "archives": archive.ARCHIVES,
        "periodSeconds": PERIOD,
        "delaySeconds": DELAY,
        "rowBytes": ROW,
        "overheadBytes": list(OVERHEAD),
    }


@dataclass
class Daily:
    active: int = 0
    selected: int = 0
    revisions: Counter = field(default_factory=Counter)
    cuts: list = field(default_factory=list)


def clocks(start, end, active):
    """Count successful initial offsets of a rotating one-item query."""
    need(0 < start < end <= DAY and active > 0)
    wait = PERIOD - start % PERIOD + DELAY
    available = end - start - wait
    return wait, min(active, max(0, (available + PERIOD - 1) // PERIOD))


def slots(times, days):
    """Return at most one changed record per station per request after bootstrap."""
    ret = defaultdict(set)
    for stamp in times:
        d, remainder = divmod(stamp, DAY)
        midnight = d * DAY
        tick = remainder // PERIOD + 1
        if midnight in days and remainder and tick < REQUESTS:
            ret[midnight].add(tick)
    return ret


def band(active):
    need(active > 0)
    if active == 1:
        return "one"
    if active < 10:
        return "2-9"
    return "10-29" if active < 30 else "30+"


def record(daily, size, stats, phases):
    """Count traffic in station records and requests, independent of encoding."""
    n = daily.active
    rows = size + daily.revisions.total()
    full = size * (1 + len(daily.revisions))
    selected = n + daily.selected
    need(1 <= n <= size and n <= selected <= rows <= full)
    stats.update(
        groupDays=1,
        watches=n,
        publicRows=rows,
        fullRows=full,
        subsetRows=selected,
        initialRows=size,
        publicGets=REQUESTS,
        itemGets=REQUESTS * n,
        occupiedTicks=len(daily.revisions),
        first=len(daily.cuts),
        confirmed=0,
        brief=0,
        briefConfirmed=0,
        waitTotal=0,
    )
    for overhead in OVERHEAD:
        # Require a strict win even against item reads with zero response bodies.
        floor = n * REQUESTS * overhead
        stats[f"deltaWins{overhead}"] += REQUESTS * overhead + ROW * rows < floor
        stats[f"fullWins{overhead}"] += REQUESTS * overhead + ROW * full < floor
    for start, end in daily.cuts:
        wait, wins = clocks(start, end, n)
        brief = end - start <= 900
        stats["confirmed"] += wins > 0
        stats["brief"] += brief
        stats["briefConfirmed"] += brief and wins > 0
        stats["waitTotal"] += wait
        phases[n]["rotating"] += wins
        phases[n]["briefRotating"] += wins * brief
        # Sum the waits over all n initial offsets, before any expiry filtering.
        phases[n]["rotatingWait"] += n * wait + PERIOD * n * (n - 1) // 2


def finish(stats, phases):
    """Persist expected counts in millionths, rounding once per annual stratum."""
    for name in ("rotating", "briefRotating", "rotatingWait"):
        stats[name + "Micro"] = round(
            sum(Fraction(row[name], n) for n, row in phases.items()) * 1_000_000
        )
    return dict(stats)


def replay(year):
    price = archive.price
    trace = price.fuel.trace
    first = price.first
    groups = defaultdict(Daily)
    sizes = Counter()
    current = None
    by_day = {}
    with patch.dict(price.TRANSITIONS, archive.DAYS):
        days = set(price.calendar(year))

    def observe(place, counts):
        nonlocal current, by_day
        current = place.attrib["cp"][:2]
        need(len(current) == 2 and current.isascii() and current.isdecimal())
        sizes[current] += 1
        data = trace(place, counts)
        by_day = slots(data[1], days)
        for day, ticks in by_day.items():
            groups[current, day].revisions.update(ticks)
        return data

    def enroll(times, values, day, next_index, cap):
        # The original daily watch calls first exactly once for each enrollment.
        need(day in days and current is not None)
        daily = groups[current, day]
        daily.active += 1
        daily.selected += len(by_day.get(day, ()))
        state, i = first(times, values, day, next_index, cap)
        if i is not None:
            end = min(DAY, times[i + 1] - day) if i + 1 < len(times) else DAY
            daily.cuts.append((times[i] - day, end))
        return state, i

    with (
        patch.object(price.fuel, "trace", observe),
        patch.object(price, "first", enroll),
    ):
        counts, _ = archive.tally(year)
    need(sizes.total() == counts["automatic"])
    stats = defaultdict(Counter)
    phases = defaultdict(lambda: defaultdict(Counter))
    for (prefix, day), daily in groups.items():
        if daily.active:
            key = band(daily.active)
            record(daily, sizes[prefix], stats[key], phases[key])
    need(sum(x["watches"] for x in stats.values()) == counts["above_budget"])
    need(sum(x["first"] for x in stats.values()) == counts["first"])
    return {
        "counts": counts,
        "prefixes": len(sizes),
        "strata": {k: finish(stats[k], phases[k]) for k in STRATA if stats[k]},
    }


def combine(years):
    result = defaultdict(Counter)
    for year in years.values():
        for key, stats in year["strata"].items():
            result[key].update(stats)
            result["all"].update(stats)
    return dict(result)


def generate():
    with ProcessPoolExecutor(max_workers=3, mp_context=get_context("spawn")) as pool:
        years = dict(
            zip(archive.ARCHIVES, pool.map(replay, archive.ARCHIVES), strict=True)
        )
    return archive.encode(
        {"sources": sources(), "years": years, "total": combine(years)}
    )


def validate(data):
    base = archive.verify(archive.OUT.read_bytes())
    need(data["sources"] == sources())
    need(set(data["years"]) == set(archive.ARCHIVES))
    for year, row in data["years"].items():
        counts = row["counts"]
        need(counts == base["years"][year]["counts"] and 0 < row["prefixes"] <= 100)
        need(set(row["strata"]).issubset(STRATA))
        total = Counter()
        for key, r in row["strata"].items():
            need(all(type(v) is int and v >= 0 for v in r.values()))
            need(r["groupDays"] * REQUESTS == r["publicGets"])
            need(r["watches"] * REQUESTS == r["itemGets"])
            need(r["watches"] <= r["initialRows"] <= r["publicRows"] <= r["fullRows"])
            need(r["watches"] <= r["subsetRows"] <= r["publicRows"])
            need(r["occupiedTicks"] <= r["publicGets"] - r["groupDays"])
            need(r["briefConfirmed"] <= r["brief"] <= r["first"] <= r["watches"])
            need(r["briefConfirmed"] <= r["confirmed"] <= r["first"])
            need(r["briefRotatingMicro"] <= r["briefConfirmed"] * 10**6)
            need(
                r["briefRotatingMicro"] <= r["rotatingMicro"] <= r["confirmed"] * 10**6
            )
            need(r["rotatingWaitMicro"] >= r["waitTotal"] * 10**6)
            for overhead in OVERHEAD:
                need(
                    r[f"fullWins{overhead}"]
                    <= r[f"deltaWins{overhead}"]
                    <= r["groupDays"]
                )
            if key == "one":
                need(r["publicGets"] == r["itemGets"])
                need(r["rotatingMicro"] == r["confirmed"] * 10**6)
                need(not r["deltaWins512"])
            total.update(r)
        need(
            total["first"] == counts["first"]
            and total["watches"] == counts["above_budget"]
        )
    need(data["total"] == combine(data["years"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--raw", action="store_true", help="Reparse all eight local archives"
    )
    parser.add_argument(
        "--check", action="store_true", help="Verify the summary (default)"
    )
    args = parser.parse_args()
    raw = OUT.read_bytes()
    need(digest(raw) == PIN)
    validate(json.loads(raw))
    if args.raw:
        need(generate() == raw)
    print("Public pool archives", digest(raw))


if __name__ == "__main__":
    main()
