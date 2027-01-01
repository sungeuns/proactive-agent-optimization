"""Sensitivity of paired-device recovery to public cloud price histories."""

import argparse
import hashlib
import json
import re
import subprocess
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context

from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_window_pair as pair
from . import surprise_history as spot
from .surprise_bands import SOURCES

STEM = pair.STEM + "-market"
PLAN = pair.PLAN.with_name(STEM + "-plan.ko.md")
FILE = pair.FILE.with_name(STEM + ".json")
PLAN_SHA = "4b1f179ffe4145f44348b4443a5c6ddd585bbc391fa2ff61b6076372199ec3c8"
PIN = "020ecba37563d7e71306d1f8ed8d055100118676ac8f587c059e813e077d8c8a"
MONTHS = tuple(sorted(spot.MONTHS | SOURCES))
SOURCE = {m: (spot.MONTHS | SOURCES)[m][1] for m in MONTHS}
CREDIT = {
    "author": "Eric Pauley",
    "title": "AWS Spot Price History",
    "source": "https://doi.org/10.5281/zenodo.18249626",
    "license": "CC BY 4.0",
    "terms": "https://creativecommons.org/licenses/by/4.0/",
    "changes": "Selected Linux/UNIX zones and four weeks per month. Weekly relative thresholds and synthetic outage schedules. No claims about capacity or AWS commitments.",
}
WEEK = 604800
SUPPORT = (
    "rows",
    "selected",
    "products",
    "conflict",
    "no_open",
    "enrolled",
    "changes",
    "same_bin",
    "entries",
)
GRID = pair.s.topics.HOURLY
ZONE = re.compile(r"(apne2|euc1|use1)-az[0-9]+")


def archive(month, support):
    path = spot.ARCHIVE / f"{month}.tsv.zst"
    with path.open("rb") as f:
        require(hashlib.file_digest(f, "sha256").hexdigest() == SOURCE[month])
    series = defaultdict(dict)
    bad = set()
    with subprocess.Popen(["zstd", "-dc", str(path)], stdout=subprocess.PIPE) as stream:
        for lines, line in enumerate(stream.stdout, 1):
            if (
                line.startswith((b"apne2-az", b"euc1-az", b"use1-az"))
                and b"\tLinux/UNIX\t" in line
            ):
                key, t, price = spot.point(line, month)
                if ZONE.fullmatch(key[0]):
                    support["selected"] += 1
                    if series[key].setdefault(t, price) != price:
                        bad.add(key)
        require(stream.wait() == 0)
    support.update(rows=lines, products=len(series), conflict=len(bad))
    yield from eligible(series, bad, support)


def eligible(series, bad, support):
    for key in sorted(series):
        if key in bad:
            continue
        prices = series[key]
        if 0 not in prices:
            support["no_open"] += 1
            continue
        support["enrolled"] += 1
        times = sorted(prices)
        yield times, [prices[t] for t in times]


def units(price, anchor):
    """Ceil, so a reading equal to 99% is admitted, any excess is excluded."""
    return (2000 * price + anchor - 1) // anchor


def changes(group, week, support):
    start = week * WEEK
    events = []
    for i, (times, values) in enumerate(group):
        opening = bisect_right(times, start) - 1
        require(opening >= 0)
        anchor = before = values[opening]
        for j in range(opening + 1, bisect_right(times, start + WEEK)):
            price = values[j]
            if price != before:
                b, a = units(before, anchor), units(price, anchor)
                require((b > 1980 >= a) == (before * 100 > 99 * anchor >= price * 100))
                # Even when both prices round to the same bin this edit
                # may shorten an already pending seller guarantee.
                events.append((times[j] - start, i, b, a))
                support["entries"] += b > 1980 >= a
                support["same_bin"] += a == b
                before = price
    support["changes"] += len(events)
    return sorted(events)


def selective(events, n):
    groups = pair.engine.groups(n, 10)
    sizes = Counter(groups)
    buckets = {
        (groups[i], bisect_left(GRID, t))
        for t, i, b, a in events
        if max(1978, a) <= min(b - 1, 1982)
    }
    return len(GRID) + n + sum(sizes[g] for g, slot in buckets if slot < len(GRID) - 1)


def panel(month):
    support = dict.fromkeys(SUPPORT, 0)
    items = list(archive(month, support))
    row = pair.blank()
    for i in range(0, len(items), 100):
        group = items[i : i + 100]
        n = len(group)
        opening = [2000] * n
        for week in range(4):
            edits = changes(group, week, support)
            pair.week(row, edits, opening, opening, month, i // 100, week)
            row["selective"] += selective(edits, n)
    return row, support


def totals(doc, selected=MONTHS):
    months = tuple(selected)
    result = pair.totals(doc, "spot", months)
    for key in SUPPORT:
        result[key] = sum(doc["support"][m][key] for m in months)
    return result


def metadata():
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == PLAN_SHA)
    return {
        "plan": PLAN_SHA,
        "reference": pair.PIN,
        "archives": SOURCE,
        "credit": CREDIT,
    }


def check(doc):
    require(set(doc) == {*metadata(), "panels", "support"})
    require({k: doc[k] for k in metadata()} == metadata())
    require(
        set(doc["panels"]) == {"spot"}
        and set(doc["panels"]["spot"]) == set(doc["support"]) == set(MONTHS)
    )
    for month in MONTHS:
        raw = doc["panels"]["spot"][month]
        pair.s.topics.prior.add(pair.blank(), raw)
        a = doc["support"][month]
        require(
            set(a) == set(SUPPORT)
            and all(type(x) is int and x >= 0 for x in a.values())
        )
        require(
            a["rows"]
            >= a["selected"]
            >= a["products"]
            == a["enrolled"] + a["conflict"] + a["no_open"]
        )
        require(
            raw["item_weeks"] == 4 * a["enrolled"]
            and raw["weeks"] == 4 * ((a["enrolled"] + 99) // 100)
        )
        require(
            a["changes"] >= a["same_bin"] + a["entries"]
            and a["entries"] >= raw["target"] >= raw["strict"]
        )
        require(
            raw["hourly"]
            == 169 * (raw["weeks"] + raw["item_weeks"])
            >= raw["selective"]
        )
        require(
            raw["base"]
            == raw["weeks"]
            + raw["item_weeks"]
            + raw["publications"]
            + raw["deliveries"]
        )
        for scenarios in raw["gaps"].values():
            single = scenarios["single"]
            require(single["arms"] == scenarios["same"]["arms"])
            ideal = scenarios["complement"]
            require(
                not (ideal["checks"] or ideal["dropped"])
                and ideal["arms"]["recent"]["strict"] == raw["strict"]
            )
            for result in scenarios.values():
                require(result["fresh"] <= result["checks"] <= 7 * raw["item_weeks"])
                require(
                    result["naive_both"]
                    <= result["naive_union"]
                    <= result["oracle"]
                    <= raw["target"] - raw["infeasible"]
                )
                for key, arm in result["arms"].items():
                    require(
                        arm["strict"]
                        == arm["primary"] + arm["backup"]
                        <= result["oracle"]
                    )
                    require(arm["backup"] <= arm["backup_attempts"] <= arm["attempts"])
                    require(
                        arm["strict"]
                        == single["arms"][key]["strict"] + arm["gained"] - arm["lost"]
                    )
    return doc


def measure():
    doc = metadata() | {"support": {}, "panels": {"spot": {}}}
    with ProcessPoolExecutor(4, mp_context=get_context("spawn")) as pool:
        for m, (row, support) in zip(MONTHS, pool.map(panel, MONTHS), strict=True):
            doc["support"][m] = support
            doc["panels"]["spot"][m] = row
    return check(doc)


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    require(raw == pair.base.canonical(doc) and hashlib.sha256(raw).hexdigest() == PIN)
    return check(doc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    args = parser.add_mutually_exclusive_group()
    args.add_argument("--measure", action="store_true")
    args.add_argument("--replay", action="store_true")
    flags = parser.parse_args()
    if flags.measure:
        require(not FILE.exists())
        doc = measure()
        with FILE.open("xb") as f:
            f.write(pair.base.canonical(doc))
        print(hashlib.sha256(FILE.read_bytes()).hexdigest())
    else:
        doc = read()
        if flags.replay:
            require(doc == measure())
    result = totals(doc)
    print(result["entries"], result["target"], result["gaps"]["360"]["independent"])
