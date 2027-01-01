"""Compare equal visit counts per station using the realized signal budgets."""

import argparse
import hashlib
import json
from xml.etree import ElementTree
from zipfile import ZipFile

from tools.sale_times import require, unique

from . import lantern_latch_pulse_clock_field as clock

wake, prior, source = clock.wake, clock.prior, clock.source
START, END = clock.SPLIT, clock.END
DAYS = (END - START) // source.DAY
NOON = clock.timer(START, END, 12)
SLOTS = (18, 6, 9, 15)
MODES = ("all", "individual")
OUT = clock.OUT.with_name("lantern-latch-pulse-budget-field.json")
PLAN = clock.PLAN.with_name("lantern-latch-pulse-budget-field-plan.ko.md")
PLAN_SHA = "64d3609796019a623df8ff8a71f1841a0df3e64d6751f4dc7a4d8ec1a2e68e7d"
PIN = "fcd9abecc17dcb8afd4c3d1a7d9920ffe0cf3d2a9fb7c3e136bd7e41b9db1858"


def uniform(n):
    require(type(n) is int and 1 <= n <= END - START)
    return [START + (END - START) * i // n for i in range(1, n + 1)]


def evening(n):
    """Keep each noon and fill extra slots on evenly distributed days."""
    require(type(n) is int and len(NOON) <= n <= len(NOON) + DAYS * len(SLOTS))
    remaining = n - len(NOON)
    ticks = list(NOON)
    for hour in SLOTS:
        count = min(remaining, DAYS)
        for i in range(count):
            day = (2 * i + 1) * DAYS // (2 * count)
            ticks.append(START + day * source.DAY + hour * 3600)
        remaining -= count
    return sorted(ticks)


def empty():
    return {
        "credit": prior.CREDIT,
        "plan_sha256": PLAN_SHA,
        "stations": 0,
        "episodes": 0,
        "drops": 0,
        "modes": {
            mode: {
                "signal": dict.fromkeys(wake.VISITS + wake.SIGNALS, 0),
                "uniform": dict.fromkeys(wake.VISITS, 0),
                "evening": dict.fromkeys(wake.VISITS, 0),
                "matched_stations": 0,
                "no_extra": 0,
                "over_112_extra": 0,
                "max_extra": 0,
            }
            for mode in MODES
        },
    }


def replay_station(doc, key, times, prices):
    episodes, drops, check = clock.window(times, prices, START, END)
    doc["stations"] += 1
    doc["episodes"] += episodes
    doc["drops"] += len(drops)
    for mode in MODES:
        rows = doc["modes"][mode]
        kept = (
            drops
            if mode == "all"
            else [t for t in drops if not wake.omit(f"{key}:{t}")]
        )
        actual = wake.schedule(rows["signal"], NOON, drops, kept, 1)
        n = len(actual)
        for name, visits in (
            ("signal", actual),
            ("uniform", uniform(n)),
            ("evening", evening(n)),
        ):
            require(len(visits) == n and visits == sorted(set(visits)))
            require(START < visits[0] and visits[-1] == END)
            check(rows[name], visits)
        rows["matched_stations"] += 1
        extra = n - len(NOON)
        rows["no_extra"] += extra == 0
        rows["over_112_extra"] += extra > DAYS
        rows["max_extra"] = max(rows["max_extra"], extra)


def report():
    path = source.ARCHIVE
    require(hashlib.sha256(path.read_bytes()).hexdigest() == source.DIGEST)
    doc = empty()
    support = dict.fromkeys(prior.SUPPORT, 0)
    seen = set()
    with ZipFile(path) as z, z.open("PrixCarburants_annuel_2025.xml") as raw:
        for _, station in ElementTree.iterparse(raw):
            if station.tag != "pdv":
                continue
            key = station.attrib["id"]
            require(key not in seen)
            seen.add(key)
            if station.find('./horaires[@automate-24-24="1"]') is not None:
                data = source.trace(station)
                if data:
                    sample = prior.select(data, support)
                    if sample:
                        replay_station(doc, key, *sample)
            station.clear()
    return doc


def validate(doc):
    ref = clock.read()
    require(set(doc) == set(empty()) and doc["credit"] == prior.CREDIT)
    require(
        doc["plan_sha256"] == PLAN_SHA == hashlib.sha256(PLAN.read_bytes()).hexdigest()
    )
    stations = doc["stations"]
    for field, original in (
        ("stations", "stations"),
        ("episodes", "test_episodes"),
        ("drops", "test_drops"),
    ):
        require(type(doc[field]) is int and doc[field] == ref[original])
    require(set(doc["modes"]) == set(MODES))
    for mode, rows in doc["modes"].items():
        require(set(rows) == set(empty()["modes"][mode]))
        for key in ("matched_stations", "no_extra", "over_112_extra", "max_extra"):
            require(type(rows[key]) is int and rows[key] >= 0)
        require(rows["matched_stations"] == stations)
        require(rows["no_extra"] + rows["over_112_extra"] <= stations)
        require(rows["max_extra"] <= DAYS * len(SLOTS))
        require((rows["max_extra"] > DAYS) == (rows["over_112_extra"] > 0))
        signal = rows["signal"]
        require(signal == ref["plus"]["noon"][mode])
        require(
            rows["max_extra"]
            <= signal["extra"]
            <= (stations - rows["no_extra"]) * rows["max_extra"]
        )
        for key in ("signal", "uniform", "evening"):
            row = rows[key]
            prior.counts(row, wake.VISITS + (wake.SIGNALS if key == "signal" else ()))
            wake.check_score(row, doc["episodes"])
            require(row["visits"] == signal["visits"])
        require(rows["evening"]["ended"] <= ref["fixed"]["noon"]["ended"])
    return doc


def read():
    raw = OUT.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == PIN)
    doc = json.loads(raw, object_pairs_hook=unique)
    require(prior.canonical(doc) == raw)
    return validate(doc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    saved = read()
    if args.replay:
        require(prior.canonical(report()) == prior.canonical(saved))
    print(
        "stations",
        saved["stations"],
        "episodes",
        saved["episodes"],
        "drops",
        saved["drops"],
    )
    print("mode policy visits active ended")
    for name, group in saved["modes"].items():
        for key in ("signal", "uniform", "evening"):
            row = group[key]
            print(name, key, row["visits"], row["active"], row["ended"])
