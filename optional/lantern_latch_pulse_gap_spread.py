"""Stress public page subscriptions with dispersed ten-percent watch lists.

Ten fixed offsets replay the same catalogs, weeks and schedules. These are
overlapping scenarios, not independent replicates. No watch order is inferred
from prices, and frames keep their original catalog and page positions.
"""

import argparse
import hashlib
import json
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context

from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_density as density

ref, base, rhythm = density.ref, density.base, density.rhythm
MAIN, EXTRA, YEARS = density.MAIN, density.EXTRA, density.YEARS
WEEK = density.WEEK
STEM = ref.field.STEM + "-spread"
PLAN = ref.source.ROOT / "research" / f"{STEM}-plan.ko.md"
FILE = ref.source.ROOT / "results/measured" / f"{STEM}.json"
PLAN_SHA = "859b53d416ab80f0f81dec9a840eb9605ab03449f93777d3ade1138ea13bb674"
PIN = "62564ed43ad0dfd01b8b839be80d0596a206933798366ec738cf5827bf142338"
CREDIT = density.CREDIT | {
    "changes": "Ten dispersed watch lists per catalog. French diesel price notices simulate page subscriptions and reads. No observed usage or alerts."
}
SIZES = (100, 500)
OFFSETS = range(10)


def selection(n, offset):
    """One fixed position per ten items. Wrap only the final short block."""
    require(type(n) is int and 1 <= n <= 500)
    require(type(offset) is int and offset in OFFSETS)
    return frozenset(i + offset % min(10, n - i) for i in range(0, n, 10))


def plans(frames, caps, chosen):
    # Every page is occupied. Mask private limits without filtering the public
    # input, so all drops can still start the clock in their original scope.
    masked = [cap if i in chosen else 0 for i, cap in enumerate(caps)]
    _, options = density.plans(frames, masked, len(caps))
    if len(caps) <= 20:
        options["pages"] = options["paged_store"] = options["public"]
    subset = [f for f in frames if int.from_bytes(f[:2]) in chosen]
    sent, size, times = density.bundles(subset, masked)
    options["matched"] = (sent, size, [(t, 0) for t in times], 1)
    return len(subset), options


def score(row, frames, caps, chosen, episodes):
    c, arms = row["counts"], row["arms"]
    watched = [e for e in episodes if e[2] in chosen]
    c["weeks"] += 1
    c["episodes"] += len(watched)
    ended = sum(b <= WEEK for _, b, _ in watched)
    c["ended"] += ended
    c["close"] += len(watched) - ended
    c["all_frames"] += len(frames)
    monitored, options = plans(frames, caps, chosen)
    c["watched_frames"] += monitored
    found, hourly = ref.seen(watched, density.CLOCKS["hourly"])
    density.charge(
        arms["hourly"], len(density.CLOCKS["hourly"]), (found, len(hourly), len(hourly))
    )
    found, three = ref.seen(watched, density.CLOCKS["three_hour"])
    require(three <= hourly)
    density.charge(
        arms["three_hour"],
        len(density.CLOCKS["three_hour"]),
        (found, len(three), len(three)),
    )
    for name, (sent, size, tickets, closes) in options.items():
        # All pages share one store budget. Closes are guaranteed per read scope.
        limited = density.outcomes(watched, tickets[:14], closes, hourly)
        n = len(tickets)
        density.charge(
            arms[name], closes + min(14, n), limited, sent, size, max(0, n - 14)
        )
        full = density.outcomes(watched, tickets, closes, hourly) if n > 14 else limited
        density.charge(arms[name + "_uncapped"], closes + n, full, sent, size)


def store(rows, stations):
    n = len(stations)
    choices = [selection(n, i) for i in OFFSETS]
    pages = (n + 19) // 20
    for i, chosen in enumerate(choices):
        c = rows[str(i)]["counts"]
        c["catalogs"] += 1
        c["stations"] += n
        c["watched"] += len(chosen)
        c["pages"] += pages
        c["subscribed"] += pages
    caps = [prices[0] - 20 for _, prices in stations]
    for week in range(4, 24):
        frames = list(ref.trigger.messages(stations, week))
        episodes = []
        for sku, (times, prices) in enumerate(stations):
            path = rhythm.poll.years.events.week(
                times, prices, base.START + week * WEEK
            )
            episodes.extend(
                (a, b, sku) for a, b in rhythm.poll.early.intervals(path, caps[sku])
            )
        for i, chosen in enumerate(choices):
            score(rows[str(i)], frames, caps, chosen, episodes)


def panel(year):
    support = dict.fromkeys(ref.field.SUPPORT, 0)
    stations = []
    for times, raw in ref.field.histories(year, YEARS[year], support):
        prices = rhythm.holdout.normalize(raw) if int(year) <= 2021 else raw
        stations.append((times, prices))
    require(len(stations) == support["selected"])
    result = {}
    for n in SIZES:
        rows = {str(i): density.blank() for i in OFFSETS}
        for start in range(0, len(stations), n):
            store(rows, stations[start : start + n])
        result[str(n)] = rows
    return result


def totals(doc, size=100, offset=0, selected=MAIN):
    """Use offset='prefix' for the existing localized comparison."""
    return density.totals(doc, size, str(offset), selected)


def validate(row, previous):
    require(set(row) == {"counts", "arms"} and set(row["arms"]) == set(density.ARMS))
    c, arms = row["counts"], row["arms"]
    base.counts(c, density.COUNTS)
    prefix, all_items = previous["tenth"], previous["all"]
    for k in ("stations", "catalogs", "pages", "watched", "weeks", "all_frames"):
        require(c[k] == prefix["counts"][k])
    require(c["subscribed"] == c["pages"])
    require(
        c["ended"] + c["close"]
        == c["episodes"]
        <= c["watched_frames"]
        <= c["all_frames"]
    )
    require(c["episodes"] <= all_items["counts"]["episodes"])
    hourly = arms["hourly"]["within3h"]
    for name, arm in arms.items():
        base.counts(arm, density.FIELDS)
        require(c["close"] <= arm["found"] <= c["episodes"])
        require(arm["both_within3h"] <= min(hourly, arm["within3h"]))
        require(arm["within3h"] <= arm["found"])
        require(arm["within3h"] + hourly - arm["both_within3h"] <= c["episodes"])
        require(arm["peak"] <= arm["requests"] <= arm["peak"] * c["weeks"])
        if name in density.CLOCKS:
            require(arm["both_within3h"] == arm["within3h"])
            require(
                all(
                    arm[k] == prefix["arms"][name][k]
                    for k in density.FIELDS
                    if k not in ("found", "within3h", "both_within3h")
                )
            )
            continue
        source = name.removesuffix("_uncapped")
        if source == "matched":
            require(arm["frames"] == c["watched_frames"])
        else:
            require(arm["frames"] == c["all_frames"])
            require(arm["sent"] == all_items["arms"][name]["sent"])
        require(arm["bytes"] == 16 * arm["frames"] and arm["sent"] <= arm["frames"])
        closes = 20 * c["subscribed"] if source == "pages" else c["weeks"]
        require(closes <= arm["requests"] <= closes + c["episodes"])
        require(arm["overflow_weeks"] <= min(c["weeks"], arm["skipped"]))
        if name == source:
            free = arms[name + "_uncapped"]
            require(all(arm[k] == free[k] for k in ("frames", "sent", "bytes")))
            require(
                all(
                    arm[k] <= free[k]
                    for k in ("peak", "found", "within3h", "both_within3h")
                )
            )
            require(arm["requests"] <= closes + c["weeks"] * 14)
            require(arm["requests"] + arm["skipped"] == free["requests"])
            require(arm["skipped"] or arm == free)
        else:
            require(arm["skipped"] == 0)


def check(doc):
    require(set(doc) == {"plan", "credit", "reference", "panels"})
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == PLAN_SHA == doc["plan"])
    require(doc["credit"] == CREDIT and doc["reference"] == density.PIN)
    require(doc["panels"].keys() == YEARS.keys())
    prior = density.read()["panels"]
    for year, sizes in doc["panels"].items():
        require(set(sizes) == set(map(str, SIZES)))
        for size, rows in sizes.items():
            previous = prior[year][size]
            require(set(rows) == {"prefix", *map(str, OFFSETS)})
            require(rows["prefix"] == previous["tenth"])
            for i in OFFSETS:
                validate(rows[str(i)], previous)
    return doc


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    require(hashlib.sha256(raw).hexdigest() == PIN and base.canonical(doc) == raw)
    return check(doc)


def measure():
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == PLAN_SHA)
    prior = density.read()["panels"]
    with ProcessPoolExecutor(3, mp_context=get_context("spawn")) as pool:
        panels = dict(zip(YEARS, pool.map(panel, YEARS), strict=True))
    for year, sizes in panels.items():
        for size, rows in sizes.items():
            rows["prefix"] = prior[year][size]["tenth"]
    return check(
        {"plan": PLAN_SHA, "credit": CREDIT, "reference": density.PIN, "panels": panels}
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--measure", action="store_true")
    group.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.measure:
        data = measure()
        with FILE.open("xb") as stream:
            stream.write(base.canonical(data))
        print(hashlib.sha256(FILE.read_bytes()).hexdigest())
    else:
        data = read()
        if args.replay:
            require(measure() == data)
    for years in (MAIN, EXTRA):
        for size in SIZES:
            dispersed = [totals(data, size, i, years) for i in OFFSETS]
            prefix = totals(data, size, "prefix", years)
            for key in density.SOURCES:
                actions = [r["arms"][key]["actions"] for r in dispersed]
                passes = sum(r["arms"][key]["paired_target"] for r in dispersed)
                print(
                    len(years),
                    size,
                    key,
                    prefix["arms"][key]["actions"],
                    min(actions),
                    max(actions),
                    passes,
                )
