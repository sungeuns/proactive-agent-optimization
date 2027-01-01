"""Offline wake schedules over the same French diesel histories and private caps."""

import argparse
import hashlib
import json
from bisect import bisect_right
from xml.etree import ElementTree
from zipfile import ZipFile

from tools.sale_times import require, unique

from . import lantern_latch_pulse_continuous_field as prior

source = prior.source
START, END = prior.START, prior.END
OUT = prior.OUT.with_name("lantern-latch-pulse-wake-field.json")
PLAN = prior.PLAN.with_name("lantern-latch-pulse-wake-field-plan.ko.md")
PLAN_SHA = "4fcbb12e9a35e62182d9aa0b1f19cdeb7389d56e91b774965576175bb71956ca"
PIN = "34fbb3a976de59f724c23cf5afcc699b1a7d3931ebdddb3899cf31c1f49fa8d1"
FIXED = {"daily": (24, 24), "six": (6, 6), "twenty": (20, 20), "noon": (12, 24)}
LOSSES = ("all", "individual", "station")
DELAYS = (0, 1, 6)
VISITS = (
    "visits",
    "no_update",
    "stale",
    "stale_active",
    "active",
    "ended",
    "reentries",
)
SIGNALS = ("lost", "late", "merged", "extra")


def fixed(first, interval):
    return tuple(range(START + first * 3600, END, interval * 3600)) + (END,)


SCHEDULES = {k: fixed(*v) for k, v in FIXED.items()}


def empty():
    return {
        "credit": prior.CREDIT,
        "plan_sha256": PLAN_SHA,
        "support": dict.fromkeys(prior.SUPPORT, 0),
        "episodes": 0,
        "drops": 0,
        "silent_stations": 0,
        "fixed": {k: dict.fromkeys(VISITS, 0) for k in FIXED},
        "daily_plus": {
            loss: {str(h): dict.fromkeys(VISITS + SIGNALS, 0) for h in DELAYS}
            for loss in LOSSES
        },
    }


def omit(token):
    return int(hashlib.sha256(token.encode("ascii")).hexdigest(), 16) % 10 == 0


def schedule(row, daily, drops, kept, delay):
    arrivals = {t + delay * 3600 for t in kept if t + delay * 3600 <= END}
    visits = sorted(arrivals.union(daily))
    extra = len(visits) - len(daily)
    row["lost"] += len(drops) - len(kept)
    row["late"] += len(kept) - len(arrivals)
    row["merged"] += len(arrivals) - extra
    row["extra"] += extra
    return visits


def score(row, visits, times, prices, cap, latest, episodes):
    """Evaluate the actual latest quote on wake, regardless of which signal fired."""
    anchor = bisect_right(times, START) - 1
    active = stale = stale_active = no_update = reentries = 0
    for visit in visits:
        idx = bisect_right(times, visit, lo=anchor) - 1
        old = visit - times[idx] > source.WEEK
        stale += old
        no_update += idx == anchor
        if latest[idx] > anchor:
            active += 1
            stale_active += old
            reentries += prices[anchor] <= cap
        anchor = idx
    row["visits"] += len(visits)
    row["no_update"] += no_update
    row["stale"] += stale
    row["stale_active"] += stale_active
    row["active"] += active
    row["reentries"] += reentries
    row["ended"] += episodes - active


def replay_station(doc, key, times, prices):
    cap = prices[0] - 20
    base = bisect_right(times, START)
    require(0 < base <= len(prices) == len(times) and times[-1] <= END)
    # Indices before START are never queried. Use the first post-START crossing
    # as the first candidate, even on stations already in budget at START.
    latest = [-1] * base
    drops = []
    changes = episodes = 0
    for i in range(base, len(times)):
        previous, price = prices[i - 1], prices[i]
        changes += price != previous
        if price < previous:
            drops.append(times[i])
        if previous > cap >= price:
            latest.append(i)
            episodes += 1
        else:
            latest.append(-1 if price > cap else latest[-1])
    support = doc["support"]
    support["selected"] += 1
    support["scored_updates"] += len(times) - base
    support["scored_changes"] += changes
    support["no_updates"] += len(times) == base
    support["unchanged"] += not changes
    support["max_changes"] = max(support["max_changes"], changes)
    doc["episodes"] += episodes
    doc["drops"] += len(drops)
    silent = omit(key)
    doc["silent_stations"] += silent
    kept = {
        "all": drops,
        "individual": [t for t in drops if not omit(f"{key}:{t}")],
        "station": [] if silent else drops,
    }
    for name, visits in SCHEDULES.items():
        score(doc["fixed"][name], visits, times, prices, cap, latest, episodes)
    for mode, received in kept.items():
        for h in DELAYS:
            row = doc["daily_plus"][mode][str(h)]
            visits = schedule(row, SCHEDULES["daily"], drops, received, h)
            score(row, visits, times, prices, cap, latest, episodes)


def report():
    path = source.ARCHIVE
    require(hashlib.sha256(path.read_bytes()).hexdigest() == source.DIGEST)
    doc = empty()
    support = doc["support"]
    ids = set()
    with ZipFile(path) as z, z.open("PrixCarburants_annuel_2025.xml") as raw:
        for _, station in ElementTree.iterparse(raw):
            if station.tag != "pdv":
                continue
            key = station.attrib["id"]
            require(key not in ids)
            ids.add(key)
            support["stations"] += 1
            if station.find('./horaires[@automate-24-24="1"]') is not None:
                support["automatic"] += 1
                data = source.trace(station)
                if data:
                    sample = prior.select(data, support)
                    if sample:
                        replay_station(doc, key, *sample)
            station.clear()
    return doc


def check_score(row, episodes):
    require(row["ended"] + row["active"] == episodes)
    require(row["reentries"] <= row["active"] <= row["visits"] - row["no_update"])
    require(row["stale_active"] <= min(row["active"], row["stale"]))
    require(row["stale"] <= row["visits"])


def validate(doc):
    baseline = prior.read()
    require(set(doc) == set(empty()) and doc["credit"] == prior.CREDIT)
    require(
        doc["plan_sha256"] == PLAN_SHA == hashlib.sha256(PLAN.read_bytes()).hexdigest()
    )
    prior.counts(doc["support"], prior.SUPPORT)
    require(doc["support"] == baseline["support"])
    selected = doc["support"]["selected"]
    for key in ("episodes", "drops", "silent_stations"):
        require(type(doc[key]) is int and doc[key] >= 0)
    episodes = doc["episodes"]
    require(episodes == baseline["hours"]["24"]["episodes"])
    require(episodes <= doc["drops"] <= doc["support"]["scored_changes"])
    require(doc["silent_stations"] <= selected)
    require(set(doc["fixed"]) == set(FIXED))
    for key, row in doc["fixed"].items():
        prior.counts(row, VISITS)
        check_score(row, episodes)
        require(row["visits"] == len(SCHEDULES[key]) * selected)
    for key, h in (("daily", "24"), ("six", "6")):
        ref = baseline["hours"][h]
        require(doc["fixed"][key] == {k: ref[k] for k in VISITS})
    daily = doc["fixed"]["daily"]
    require(set(doc["daily_plus"]) == set(LOSSES))
    for mode, rows in doc["daily_plus"].items():
        require(set(rows) == set(map(str, DELAYS)))
        for h, row in rows.items():
            prior.counts(row, VISITS + SIGNALS)
            check_score(row, episodes)
            require(sum(row[k] for k in SIGNALS) == doc["drops"])
            require(row["visits"] == daily["visits"] + row["extra"])
            require(row["lost"] == rows["0"]["lost"])
            require(row["ended"] <= daily["ended"])
            require(row["ended"] >= doc["daily_plus"]["all"][h]["ended"])
            require(row["late"] == 0 or h != "0")
            require(row["lost"] == 0 or mode != "all")
    require(doc["daily_plus"]["all"]["0"]["ended"] == 0)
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
    print("episodes", saved["episodes"], "drops", saved["drops"])
    print("policy visits active ended")
    for name, row in saved["fixed"].items():
        print(name, row["visits"], row["active"], row["ended"])
    for mode, rows in saved["daily_plus"].items():
        for h, row in rows.items():
            print(f"daily+{mode}/{h}h", row["visits"], row["active"], row["ended"])
