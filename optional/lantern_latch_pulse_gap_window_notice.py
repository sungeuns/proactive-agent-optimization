"""Fixed lead time for every merchant price change. Independent weekly replays."""

import argparse
import hashlib
import json
from bisect import bisect_left, bisect_right
from concurrent.futures import ProcessPoolExecutor
from itertools import pairwise
from multiprocessing import get_context

from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_window_cost as grid

prior, core, base, ref = grid.prior, grid.core, grid.base, grid.ref
MAIN, EXTRA, YEARS, SIZES, WEEK = (
    grid.MAIN,
    grid.EXTRA,
    grid.YEARS,
    grid.SIZES,
    grid.WEEK,
)
STEM = ref.field.STEM + "-window-notice"
PLAN = ref.source.ROOT / "research" / f"{STEM}-plan.ko.md"
FILE = ref.source.ROOT / "results/measured" / f"{STEM}.json"
PLAN_SHA = "7739b07e54373ce36c52e94d868e3e063ff90a75bee24236f7a351f2e25feba6"
PIN = "39fabb383ccf270178d22cd156100d7fc78a1a702d15af0c0f22f708b5677888"
CREDIT = prior.CREDIT | {
    "changes": "French diesel observations as desired price edits, shifted by fixed public notice. No real notices, offers, screens or transactions."
}
LEADS = (1, 4, 5, 10, 30, 60)
FLAGS = ("same", "short", "long", "short_500", "long_500")
EFFECTS = (
    "higher",
    "lower",
    "tail",
    "deferred_entries",
    "sent",
    "requests",
    "skipped",
    "timely",
)
PAIRS = (
    "paired",
    "paired_short",
    "paired_long",
    "paired_long_500",
    "strict_short",
    "strict_long",
    "strict_long_500",
)


def blank():
    return {
        "weeks": 0,
        "episodes": 0,
        "edits": 0,
        "arms": dict.fromkeys(grid.ARMS, 0),
        "leads": {
            str(d): dict.fromkeys((*EFFECTS, *FLAGS, *PAIRS), 0)
            | {"arms": {name: dict.fromkeys(FLAGS, 0) for name in grid.ARMS}}
            for d in LEADS
        },
    }


def quote(path, at, lead):
    """The queue includes only requests that have arrived by at."""
    times, values = path
    arrived = bisect_right(times, at)
    active = bisect_right(times, at - lead, hi=arrived)
    until = min(WEEK, (times[active] if active < arrived else at) + lead)
    return values[active], until


def distortion(path, lead):
    times, values = path
    higher = lower = 0
    boundaries = sorted(
        set(times) | {t + lead for t in times if t + lead <= WEEK} | {WEEK}
    )
    for t, end in pairwise(boundaries):
        desired = values[bisect_right(times, t)]
        actual = values[bisect_right(times, t - lead)]
        if actual > desired:
            higher += end - t
        elif actual < desired:
            lower += end - t
    return higher, lower


def lengths(bucket, left):
    bucket["same"] += 1
    for key, cut in (
        ("short", 700),
        ("long", 3630),
        ("short_500", 1200),
        ("long_500", 4130),
    ):
        bucket[key] += left > cut


def week(row, edits, bounds, caps):
    paths, spans, reads, _ = grid.inputs(edits, bounds, caps)
    marked = core.pairs(core.publish(edits, bounds), caps)
    row["edits"] += len(edits)
    row["episodes"] += len(spans)
    row["weeks"] += 1
    for arm in grid.ARMS:
        row["arms"][arm] += len(reads[arm])
    for delay in LEADS:
        bucket = row["leads"][str(delay)]
        for path in paths.values():
            high, low = distortion(path, delay)
            bucket["higher"] += high
            bucket["lower"] += low
            bucket["tail"] += len(path[0]) - bisect_right(path[0], WEEK - delay)
        for arm in grid.ARMS:
            for k, (seen, saved) in reads[arm].items():
                item, start, _ = spans[k]
                price, until = quote(paths[item], seen, delay)
                if seen >= start + delay and saved == price:
                    lengths(bucket["arms"][arm], (until - seen) * 1000)
        shifted = [(t + delay, trigger) for t, trigger in marked if t + delay <= WEEK]
        visits, sent, skipped = core.fit.schedule(shifted, 150, 600, 56)
        bucket["requests"] += len(visits)
        bucket["sent"] += sent
        bucket["skipped"] += skipped
        for k, (item, start, end) in enumerate(spans):
            if start + delay > WEEK:
                bucket["deferred_entries"] += 1
                continue
            seen = visits[bisect_left(visits, start + delay)]
            if seen >= end + delay or seen > start + delay + 10800:
                continue
            bucket["timely"] += 1
            price, until = quote(paths[item], seen, delay)
            require(
                price <= caps[item] and seen <= until <= min(end + delay, seen + delay)
            )
            left = (until - seen) * 1000
            lengths(bucket, left)
            if k not in reads["hourly"]:
                continue
            bucket["paired"] += 1
            for kind, elapsed, cut in (
                ("short", 0, 700),
                ("long", 0, 3630),
                ("long_500", 500, 4130),
            ):
                if left <= cut or (seen - start - delay) * 1000 + elapsed > 10800000:
                    continue
                bucket["paired_" + kind] += 1
                if (
                    seen - start
                ) * 1000 + elapsed <= 10800000 and seen * 1000 + elapsed < end * 1000:
                    bucket["strict_" + kind] += 1


def panel(year):
    support = dict.fromkeys(ref.field.SUPPORT, 0)
    items = [
        (ts, grid.band.rhythm.holdout.normalize(raw) if int(year) <= 2021 else raw)
        for ts, raw in ref.field.histories(year, YEARS[year], support)
    ]
    require(len(items) == support["selected"])
    result = {}
    for size in SIZES:
        row = result[str(size)] = blank()
        for i in range(0, len(items), size):
            group = items[i : i + size]
            anchors = [values[0] for _, values in group]
            caps = [a - 20 for a in anchors]
            bounds = [(a - 22, a - 18) for a in anchors]
            for w in range(4, 24):
                week(row, grid.band.events(group, w), bounds, caps)
    return result


def add(target, row):
    require(type(row) is dict and row.keys() == target.keys())
    for key, x in row.items():
        if type(target[key]) is dict:
            add(target[key], x)
        else:
            require(type(x) is int and x >= 0)
            target[key] += x


def totals(doc, size=100, selected=MAIN):
    row = blank()
    for year in selected:
        add(row, doc["panels"][year][str(size)])
    return row


def validate(group, maximum, lead):
    require(
        0
        <= group["long_500"]
        <= group["long"]
        <= group["short_500"]
        <= group["short"]
        <= group["same"]
        <= maximum
    )
    if lead < 4:
        require(not group["long"])
    if lead < 5:
        require(not group["long_500"])


def check(doc):
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == PLAN_SHA == doc["plan"])
    require(
        doc["credit"] == CREDIT
        and doc["reference"] == prior.PIN
        and doc["panels"].keys() == YEARS.keys()
    )
    previous = prior.read()
    for year, scales in doc["panels"].items():
        require(scales.keys() == {str(s) for s in SIZES})
        for size in SIZES:
            row = totals(doc, size, (year,))
            old = previous["panels"][year][str(size)]
            require(row["episodes"] == old["episodes"] and row["weeks"] == old["weeks"])
            for name, n in row["arms"].items():
                require(n == old["arms"][name]["within3h"])
            for lead in LEADS:
                group = row["leads"][str(lead)]
                validate(group, row["episodes"], lead)
                for arm, r in group["arms"].items():
                    validate(r, row["arms"][arm], lead)
                require(group["higher"] + group["lower"] <= lead * row["edits"])
                require(group["deferred_entries"] <= group["tail"] <= row["edits"])
                require(
                    group["same"]
                    == group["timely"]
                    <= row["episodes"] - group["deferred_entries"]
                )
                require(group["paired"] <= min(row["arms"]["hourly"], group["timely"]))
                require(group["requests"] <= 57 * row["weeks"])
                for mode in ("short", "long", "long_500"):
                    require(
                        group["strict_" + mode]
                        <= group["paired_" + mode]
                        <= min(group["paired"], group[mode])
                    )
    return doc


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    require(hashlib.sha256(raw).hexdigest() == PIN and base.canonical(doc) == raw)
    return check(doc)


def measure():
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == PLAN_SHA)
    with ProcessPoolExecutor(3, mp_context=get_context("spawn")) as pool:
        panels = dict(zip(YEARS, pool.map(panel, YEARS), strict=True))
    return check(
        {"plan": PLAN_SHA, "credit": CREDIT, "reference": prior.PIN, "panels": panels}
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--measure", action="store_true")
    group.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.measure:
        doc = measure()
        with FILE.open("xb") as f:
            f.write(base.canonical(doc))
        print(hashlib.sha256(FILE.read_bytes()).hexdigest())
    else:
        doc = read()
        if args.replay:
            require(measure() == doc)
    for years in (MAIN, EXTRA):
        for size in SIZES:
            r = totals(doc, size, years)
            c = r["leads"]["5"]
            print(
                len(years),
                size,
                r["arms"],
                c["paired_long_500"],
                c["strict_long_500"],
                c["requests"] + c["sent"],
            )
