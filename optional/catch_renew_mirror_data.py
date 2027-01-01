"""What does retaining the intervening rise add to a shared price feed?"""

import argparse
import json
from bisect import bisect_right
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_handoff_data as archive
from .lantern_latch_pulse_http import ROOT, digest, need

OUT = ROOT / "results/measured/catch-renew-mirror-data.json"
PIN = "74a70a7cce98d6737a48a722f3441cf857e394bf6d1bbbb1c3b9976cb457ecfd"
DAY = archive.price.DAY
PERIOD, CHECK = 60, 10
GAPS = (0, 1, 4, 9, 29, 59)
HOLDS = (60, 300, 1800, 3600)
GROUPS = ("equal", "below")


def sources():
    raw = Path(__file__).read_bytes()
    mark = f'PIN = "{PIN}"'.encode()
    need(raw.count(mark) == 1)
    return {
        "script": digest(raw.replace(mark, b'PIN = ""')),
        "baseline": archive.PIN,
        "archives": archive.ARCHIVES,
        "credit": archive.sources()["credit"]
        | {
            "changes": "Diesel changes after fresh midnight quotes. Hypothetical caps equal to the enrollment quote, polls, missed reads and verification. Integer units through 2021 treated as 1000 per euro."
        },
        "periodSeconds": PERIOD,
        "verificationSeconds": CHECK,
        "omittedPolls": list(GAPS),
        "freshSeconds": archive.price.WEEK,
    }


def score(rise, back, end):
    """At t, a poll sees changes strictly before t. The quote must survive t+CHECK."""
    need(0 < rise < back < end <= DAY)
    tick = (back // PERIOD + 1) * PERIOD
    timely = tick + CHECK < end
    # Over all start phases the wait from return to first read is 1..PERIOD.
    latest = max(0, min(PERIOD, end - back - CHECK - 1))
    held = back - rise
    result = Counter(pairs=1, history=int(timely), historyPhases=latest)
    for cutoff in HOLDS:
        result[f"heldLT{cutoff}"] = int(held < cutoff)
    for k in GAPS:
        separation = PERIOD * (k + 1)
        result[f"extra{k}"] = int(timely and tick - separation <= rise)
        result[f"extraPhases{k}"] = max(0, min(latest, separation - held))
    return result


def day_pair(data, day):
    """None if no fresh signup, () for no direct return, otherwise its facts."""
    updates, times, prices = data
    i = bisect_right(times, day)
    j = bisect_right(updates, day)
    if not i or not j or not prices[i - 1] or updates[j - 1] < day - archive.price.WEEK:
        return None
    cap = prices[i - 1]
    if (
        i + 1 >= len(times)
        or times[i + 1] >= day + DAY
        or not prices[i] > cap >= prices[i + 1] > 0
    ):
        return ()
    end = min(DAY, times[i + 2] - day) if i + 2 < len(times) else DAY
    return (
        "equal" if prices[i + 1] == cap else "below",
        times[i] - day,
        times[i + 1] - day,
        end,
    )


def replay(year):
    price = archive.price
    original = price.watches
    groups = {g: Counter() for g in GROUPS}
    registrations = 0

    def observe(data, y, local):
        nonlocal registrations
        for day in price.calendar(y):
            event = day_pair(data, day)
            if event is None:
                continue
            registrations += 1
            if event:
                group, rise, back, end = event
                groups[group].update(score(rise, back, end))
        yield from original(data, y, local)

    with patch.object(price, "watches", observe):
        counts, _ = archive.tally(year)
    return {"baselineCounts": counts, "registrations": registrations, "groups": groups}


def combine(years):
    registrations = 0
    groups = {g: Counter() for g in (*GROUPS, "all")}
    for row in years.values():
        registrations += row["registrations"]
        for g in GROUPS:
            groups[g].update(row["groups"][g])
            groups["all"].update(row["groups"][g])
    return {"registrations": registrations, "groups": groups}


def validate(data):
    baseline = archive.verify(archive.OUT.read_bytes())
    need(data["sources"] == sources())
    need(set(data["years"]) == set(archive.ARCHIVES))
    need(data["total"] == combine(data["years"]))
    for y, row in data["years"].items():
        need(row["baselineCounts"] == baseline["years"][y]["counts"])
        need(set(row["groups"]) == set(GROUPS))
        n = row["registrations"]
        need(type(n) is int and 0 < n <= row["baselineCounts"]["days"])
        need(sum(g["pairs"] for g in row["groups"].values()) <= n)
        for g in row["groups"].values():
            need(set(g) == set(score(1, 2, 3)))
            need(all(type(v) is int and v >= 0 for v in g.values()))
            need(g["history"] <= g["pairs"])
            need(g["historyPhases"] <= PERIOD * g["pairs"])
            held = [g[f"heldLT{k}"] for k in HOLDS]
            need(held == sorted(held) and held[-1] <= g["pairs"])
            for suffix in ("", "Phases"):
                extras = [g[f"extra{suffix}{k}"] for k in GAPS]
                need(extras == sorted(extras) and extras[-1] <= g[f"history{suffix}"])
            for seconds in HOLDS:
                k = seconds // PERIOD - 1
                need(g[f"extra{k}"] <= g[f"heldLT{seconds}"])
                need(g[f"extraPhases{k}"] <= PERIOD * g[f"heldLT{seconds}"])


def generate():
    with ProcessPoolExecutor(max_workers=2, mp_context=get_context("spawn")) as pool:
        years = dict(
            zip(archive.ARCHIVES, pool.map(replay, archive.ARCHIVES), strict=True)
        )
    data = {"sources": sources(), "years": years, "total": combine(years)}
    validate(data)
    return archive.encode(data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--raw", action="store_true", help="Reparse all eight local archives"
    )
    args = parser.parse_args()
    raw = OUT.read_bytes()
    need(digest(raw) == PIN)
    validate(json.loads(raw))
    if args.raw:
        need(generate() == raw)
    print("Mirror archive replay", digest(raw))


if __name__ == "__main__":
    main()
