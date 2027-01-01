"""Replay a fixed reserve of weekly probes under delay and whole-channel outages."""

import argparse
import hashlib
import json
from concurrent.futures import ProcessPoolExecutor
from itertools import pairwise
from multiprocessing import get_context

from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_early as early

h, field, base, source = early.h, early.field, early.base, early.source
STEM = field.STEM + "-reserve"
PLAN = source.ROOT / "research" / f"{STEM}-plan.ko.md"
FILE = source.ROOT / "results/measured" / f"{STEM}.json"
PLAN_SHA = "e5aa6549544d20a36851d4b38b8bbc6d570a167ce6ff681e019a58933827ec8c"
PIN = "8a3236f5e39490ac08ab02ea29178c55490017ee63feb83faa1e9c6ea97922c5"
CREDIT = h.CREDIT | {
    "changes": "Replay of weekly diesel checks with a fixed private threshold and reserved scheduled probes. No actual notifications."
}
MODES = (*early.MODES, "off")
SLOTS = {"fixed": 4, "private": 0, "reserve1": 1, "reserve2": 2}
COUNTS = ("visits", "episodes", "close", "sent", "received", "late")
FIELDS = ("wakes", "recovered", "overlap")


def blank():
    return dict.fromkeys(COUNTS, 0) | {
        "arms": {k: dict.fromkeys(FIELDS, 0) for k in SLOTS}
    }


def schedule(triggers, reserve):
    """The fixed schedule is public in advance. Never replace overlapping wakes."""
    fixed = early.TIMES[reserve]
    prefix = triggers[: 4 - reserve]
    times = tuple(sorted(set(fixed).union(prefix)))
    return times, len(fixed) + len(prefix) - len(times)


def score(rows, path, cap, week):
    spans = early.intervals(path, cap)
    close = int(bool(spans) and spans[-1][1] > early.WEEK)
    drops = [(t, a, b) for (_, a), (t, b) in pairwise(path) if a > b]
    for mode, row in rows.items():
        arrivals, late = ([], 0) if mode == "off" else early.delivery(drops, week, mode)
        triggers = [t for t, a, b in arrivals if a > cap >= b]
        row["visits"] += 1
        row["episodes"] += len(spans)
        row["close"] += close
        row["sent"] += len(drops)
        row["received"] += len(arrivals) + late
        row["late"] += late
        for name, reserve in SLOTS.items():
            arm = row["arms"][name]
            if triggers and reserve != 4:
                times, overlap = schedule(triggers, reserve)
                arm["overlap"] += overlap
            else:
                times = early.TIMES[reserve]
            arm["wakes"] += len(times)
            if spans:
                arm["recovered"] += early.observed(spans, times)[0]


def panel(year):
    support = dict.fromkeys(field.SUPPORT, 0)
    rows = {m: blank() for m in MODES}
    for times, prices in field.histories(year, h.YEARS[year], support):
        for week in range(24):
            path = early.prior.week(times, prices, base.START + week * early.WEEK)
            score(rows, path, prices[0] - 20, week)
    return rows


def totals(doc, mode="now", years=tuple(h.YEARS)):
    result = blank()
    arms = result["arms"]
    for year in years:
        row = doc["panels"][year][mode]
        for k in COUNTS:
            result[k] += row[k]
        for name, a in arms.items():
            for k in FIELDS:
                a[k] += row["arms"][name][k]
    result["ended"] = result["episodes"] - result["close"]
    result["lost"] = result["sent"] - result["received"]
    for name, a in arms.items():
        a["found"] = result["close"] + a["recovered"]
        a["missed"] = result["episodes"] - a["found"]
        saved = arms["fixed"]["wakes"] - a["wakes"]
        a["break_even"] = (
            saved / result["sent"] if name != "fixed" and result["sent"] else None
        )
    return result


def check(doc):
    require(set(doc) == {"credit", "plan", "reference", "panels"})
    require(doc["credit"] == CREDIT and doc["reference"] == early.PIN)
    require(doc["plan"] == PLAN_SHA == hashlib.sha256(PLAN.read_bytes()).hexdigest())
    require(doc["panels"].keys() == h.YEARS.keys())
    prior = early.read()
    for year, rows in doc["panels"].items():
        require(set(rows) == set(MODES))
        for mode, row in rows.items():
            ref = early.totals(
                prior, mode="now" if mode == "off" else mode, years=(year,)
            )
            require(set(row) == set(blank()))
            base.counts({k: row[k] for k in COUNTS}, COUNTS)
            for k in COUNTS:
                if mode == "off" and k in ("received", "late"):
                    require(row[k] == 0)
                else:
                    require(row[k] == ref[k])
            arms = row["arms"]
            require(set(arms) == set(SLOTS))
            triggers = {}
            for name, reserve in SLOTS.items():
                arm = arms[name]
                base.counts(arm, FIELDS)
                regular = row["visits"] * reserve
                used = arm["wakes"] + arm["overlap"] - regular
                triggers[4 - reserve] = used
                require(regular <= arm["wakes"] <= 4 * row["visits"])
                require(arm["overlap"] <= min(regular, used))
                require(
                    used
                    <= min(row["received"] - row["late"], (4 - reserve) * row["visits"])
                )
                require(
                    arm["recovered"] <= min(arm["wakes"], ref["ceiling"] - row["close"])
                )
                if name == "fixed" or (name == "private" and mode != "off"):
                    for key in ("wakes", "recovered"):
                        require(arm[key] == ref["arms"][name][key])
                if mode == "off" and reserve in (1, 2):
                    fixed = early.totals(prior, budget=reserve, years=(year,))["arms"][
                        "fixed"
                    ]
                    require(arm["recovered"] == fixed["recovered"])
            # Counts reaching the third and fourth trigger are nested, before
            # collapsing same-second ticks into a single observation.
            third = triggers[3] - triggers[2]
            fourth = triggers[4] - triggers[3]
            require(0 <= fourth <= third <= triggers[2] // 2)
    return doc


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    require(hashlib.sha256(raw).hexdigest() == PIN and base.canonical(doc) == raw)
    return check(doc)


def measure():
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == PLAN_SHA)
    with ProcessPoolExecutor(3, mp_context=get_context("spawn")) as workers:
        panels = dict(zip(h.YEARS, workers.map(panel, h.YEARS), strict=True))
    return check(
        {"credit": CREDIT, "plan": PLAN_SHA, "reference": early.PIN, "panels": panels}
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
    for mode in MODES:
        print(mode, totals(data, mode))
