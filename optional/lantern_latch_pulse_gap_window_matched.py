"""Paired price-only and interval decisions on the identical public messages."""

import argparse
import hashlib
import json
from bisect import bisect_left, bisect_right
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from xml.etree import ElementTree
from zipfile import ZipFile

from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_window_fuel as gasoline

topics, field, base = gasoline.topics, gasoline.field, gasoline.base
engine, prior = topics.engine, topics.prior
YEARS, MAIN, EXTRA, WEEK = topics.YEARS, prior.MAIN, prior.EXTRA, prior.WEEK
STEM = field.STEM + "-window-matched"
PLAN = prior.ref.source.ROOT / "research" / f"{STEM}-plan.ko.md"
FILE = prior.ref.source.ROOT / "results/measured" / f"{STEM}.json"
PLAN_SHA = "14c21fbf2140a3b4aadf56031fccf6606901a9e7b237e5a95f26cdc3b879eb6b"
PIN = "ad7c464555881f2c69fb26f1db269a127d86b8f102e9d45354b6d19b8cf44760"
CREDIT = topics.CREDIT | {
    "changes": "French diesel and SP95. Matched public messages and private decisions, simulated attempts only."
}
FUELS = ("diesel", "SP95")
FIELDS = (
    "candidates",
    "blocked",
    "attempts",
    "valid",
    "strict",
    "repeated",
    "irrelevant",
    "opening",
)
COUNTS = (
    "weeks",
    "target",
    "episodes",
    "publications",
    "items",
    "both",
    "only_A",
    "only_B",
    "neither",
)


def blank():
    return dict.fromkeys(COUNTS, 0) | {
        "arms": {k: dict.fromkeys(FIELDS, 0) for k in "ABC"}
    }


def ledger(edits, caps, opening):
    current = list(opening)
    active = {}
    ends = {}
    for t, i, b, a in edits:
        require(current[i] == b)
        current[i] = a
        if b > caps[i] >= a:
            active[i] = t
        elif a > caps[i] and i in active:
            ends[i, active.pop(i)] = t
    for i, start in active.items():
        ends[i, start] = WEEK + 1

    def hourly(start):
        return topics.HOURLY[bisect_left(topics.HOURLY, start)]

    target = {
        k for k, e in ends.items() if hourly(k[1]) < e and hourly(k[1]) <= k[1] + 10800
    }
    return ends, target


def week(row, edits, anchors, opening):
    caps = [a - 20 for a in anchors]
    bounds = [(a - 22, a - 18) for a in anchors]
    ends, target = ledger(edits, caps, opening)
    row["weeks"] += 1
    row["target"] += len(target)
    row["episodes"] += len(ends)
    last = list(opening)
    applied = list(opening)
    origins = [0] * len(caps)
    sent = {k: set() for k in "ABC"}
    credit = {k: set() for k in "ABC"}
    pos = previous = 0
    raw = [(t * 1000, i, b, a) for t, i, b, a in edits]
    for at, items in engine.publications(raw, bounds):
        row["publications"] += 1
        row["items"] += len(items)
        # The adjudicator walks the complete public clock, even for items
        # that were never included in this or any earlier message.
        while pos < len(edits) and edits[pos][0] * 1000 + engine.LAG <= at:
            t, i, b, a = edits[pos]
            applied[i] = a
            if b > caps[i] >= a:
                origins[i] = t
            elif a > caps[i]:
                origins[i] = 0
            pos += 1
        for i, total, firm, segments, _ in items:
            require(total == applied[i])
            candidate = engine.match(segments, caps[i])
            choices = {
                "A": last[i] > caps[i] >= total,
                "B": candidate is not None,
                "C": total <= caps[i],
            }
            last[i] = total
            start = origins[i]
            key = i, start
            fresh = bool(start) and start * 1000 + engine.LAG > previous
            require(candidate == (start * 1000 + engine.LAG if fresh else None))
            request = at + 1000
            for arm, wants in choices.items():
                if not wants:
                    continue
                a = row["arms"][arm]
                a["candidates"] += 1
                if request + 3630 >= firm:
                    a["blocked"] += 1
                    continue
                a["attempts"] += 1
                if fresh:
                    require(
                        key not in sent[arm] and request < ends[key] * 1000 + engine.LAG
                    )
                    a["valid"] += 1
                    if (
                        key in target
                        and request < ends[key] * 1000
                        and request <= (start + 10800) * 1000
                    ):
                        credit[arm].add(key)
                else:
                    a["repeated" if key in sent[arm] else "irrelevant"] += 1
                    a["opening"] += not start
                sent[arm].add(key)
        previous = at
    for arm, keys in credit.items():
        row["arms"][arm]["strict"] += len(keys)
    a, b = credit["A"], credit["B"]
    row["both"] += len(a & b)
    row["only_A"] += len(a - b)
    row["only_B"] += len(b - a)
    row["neither"] += len(target - (a | b))


def series(fuel, year):
    support = dict.fromkeys((*field.SUPPORT, "missing"), 0)
    if fuel == "diesel":
        for t, values in field.histories(year, YEARS[year], support):
            yield (
                t,
                prior.grid.band.rhythm.holdout.normalize(values)
                if int(year) <= 2021
                else values,
            )
        return
    require(fuel == "SP95")
    path = gasoline.source.ARCHIVE.with_name(year + ".zip")
    with path.open("rb") as f:
        require(hashlib.file_digest(f, "sha256").hexdigest() == YEARS[year])
    ids = set()
    with ZipFile(path) as z, z.open(f"PrixCarburants_annuel_{year}.xml") as raw:
        for _, station in ElementTree.iterparse(raw):
            if station.tag != "pdv":
                continue
            key = station.attrib["id"]
            require(key not in ids)
            ids.add(key)
            selected = gasoline.select(station, year, support)
            if selected is not None:
                yield selected
            station.clear()


def panel(args):
    fuel, year = args
    stations = list(series(fuel, year))
    r = blank()
    for i in range(0, len(stations), 100):
        block = stations[i : i + 100]
        anchors = [v[0] for _, v in block]
        for w in range(4, 24):
            start = field.base.START + w * WEEK
            opening = [v[bisect_right(ts, start) - 1] for ts, v in block]
            week(r, prior.grid.band.events(block, w), anchors, opening)
    return r


def totals(doc, fuel="diesel", selected=YEARS):
    r = blank()
    for year in selected:
        prior.add(r, doc["panels"][fuel][year])
    return r


def check(doc):
    require(set(doc) == {"plan", "credit", "reference", "panels"})
    require(doc["plan"] == PLAN_SHA == hashlib.sha256(PLAN.read_bytes()).hexdigest())
    require(
        doc["credit"] == CREDIT
        and doc["reference"] == [topics.PIN, gasoline.PIN]
        and doc["panels"].keys() == set(FUELS)
    )
    old = {"diesel": topics.read(), "SP95": gasoline.read()}
    for fuel, rows in doc["panels"].items():
        require(rows.keys() == YEARS.keys())
        for year, r in rows.items():
            prior.add(blank(), r)
            baseline = old[fuel]["panels"][year]
            require(all(r[k] == baseline[k] for k in COUNTS[:5]))
            a, b, c = (r["arms"][k] for k in "ABC")
            require(
                (b["candidates"], b["valid"], b["strict"])
                == (baseline["useful"], baseline["eligible"], baseline["strict"])
            )
            require(
                r["both"] + r["only_A"] == a["strict"]
                and r["both"] + r["only_B"] == b["strict"]
            )
            require(sum(r[k] for k in COUNTS[5:]) == r["target"])
            for side in (a, b, c):
                require(
                    side["attempts"] + side["blocked"]
                    == side["candidates"]
                    <= r["items"]
                )
                require(side["strict"] <= min(side["valid"], r["target"]))
                require(
                    side["attempts"]
                    == side["valid"] + side["repeated"] + side["irrelevant"]
                )
                require(side["opening"] <= side["repeated"] + side["irrelevant"])
            require(
                a["valid"] == a["attempts"]
                and b["valid"] == b["attempts"] == c["valid"]
            )
            require(c["strict"] == b["strict"])
    return doc


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    require(hashlib.sha256(raw).hexdigest() == PIN and base.canonical(doc) == raw)
    return check(doc)


def measure():
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == PLAN_SHA)
    jobs = [(f, y) for f in FUELS for y in YEARS]
    panels = {f: {} for f in FUELS}
    with ProcessPoolExecutor(4, mp_context=get_context("spawn")) as pool:
        for (f, y), r in zip(jobs, pool.map(panel, jobs), strict=True):
            panels[f][y] = r
    return check(
        {
            "plan": PLAN_SHA,
            "reference": [topics.PIN, gasoline.PIN],
            "credit": CREDIT,
            "panels": panels,
        }
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    g = parser.add_mutually_exclusive_group()
    g.add_argument("--measure", action="store_true")
    g.add_argument("--replay", action="store_true")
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
    for fuel in FUELS:
        print(fuel, totals(doc, fuel))
