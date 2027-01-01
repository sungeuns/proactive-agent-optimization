"""Route a complete local price feed to a private watcher. No messages are sent."""

import argparse
import hashlib
import json
from bisect import bisect_left, bisect_right
from copy import deepcopy
from xml.etree import ElementTree
from zipfile import ZipFile

from tools.sale_times import require, unique

from . import lantern_latch_pulse_budget_field as budget

clock, wake, prior, source = budget.clock, budget.wake, budget.prior, budget.source
START, END, NOON = budget.START, budget.END, budget.NOON
OUT = budget.OUT.with_name("lantern-latch-pulse-relay-field.json")
PLAN = budget.PLAN.with_name("lantern-latch-pulse-relay-field-plan.ko.md")
ORIGINAL_PLAN = "6da0f3264b0130447b42521c6dacbf08cff24bbe53a9c83b5e4fe6e2fc1e92b0"
ORIGINAL_PIN = "f5e70a7a2da906ba6ed6aca19d5b557e2ac2d7f3bfafdb106ee43e6e585f2447"
PLAN_SHA = "67cd434e923eaeb319b78efd914d47d695247a416664d214c5f7768a547689f2"
PIN = "0e1d0801285eb5f4059fb752b3ef5410cbd106016fdff2a07bcd0d7533235e74"
MINUTES = (60, 5)
MODES = ("all", "individual", "message", "station")
POLICIES = ("drops", "crossing", "repeat", "conditional")
HINTS = ("events", "attempts", "delivered", "lost", "late", "merged", "extra")
SUPPORT = ("stations", "public_updates", "public_changes", "drops", "episodes")


def counters(policy):
    return wake.VISITS + HINTS + (("retry",) if policy == "conditional" else ())


def empty():
    return {
        "credit": prior.CREDIT,
        "plan_sha256": PLAN_SHA,
        "support": dict.fromkeys(SUPPORT, 0),
        "minutes": {
            str(m): {
                mode: {
                    policy: {
                        "relay": dict.fromkeys(counters(policy), 0),
                        "uniform": dict.fromkeys(wake.VISITS, 0),
                        "matched_stations": 0,
                        **(
                            {"checks_saved_vs_drops": 0}
                            if policy == "conditional"
                            else {}
                        ),
                    }
                    for policy in POLICIES
                }
                for mode in MODES
            }
            for m in MINUTES
        },
    }


def schedule(row, key, events, policy, mode, minutes, current=None):
    """Count every attempt, coalescing checks only at identical instants."""
    require(mode in MODES and policy in POLICIES and minutes in MINUTES)
    silent = mode == "station" and wake.omit(key)
    arrivals = []
    copies = 2 if policy in ("repeat", "conditional") else 1
    lost = late = attempts = 0
    for t in events:
        missed_first = False
        for i in range(copies):
            due = t + minutes * 60 + i * 300
            if i and policy == "conditional":
                if not missed_first or NOON[bisect_left(NOON, t)] <= due:
                    continue
                if not current(t, due):
                    continue
                row["retry"] += 1
            attempts += 1
            token = f"{key}:{t}" + (":2" if i and mode == "individual" else "")
            if silent or (mode in ("individual", "message") and wake.omit(token)):
                lost += 1
                missed_first = i == 0
                continue
            if due > END:
                late += 1
            else:
                arrivals.append(due)
    visits = sorted(set(arrivals).union(NOON))
    extra = len(visits) - len(NOON)
    row["events"] += len(events)
    row["attempts"] += attempts
    row["lost"] += lost
    row["late"] += late
    row["delivered"] += len(arrivals)
    row["merged"] += len(arrivals) - extra
    row["extra"] += extra
    return visits


def replay_station(doc, key, times, prices):
    n, drops, check = clock.window(times, prices, START, END)
    cap = prices[0] - 20
    watched = range(bisect_right(times, START), bisect_right(times, END))
    crossings = [times[i] for i in watched if prices[i] <= cap < prices[i - 1]]
    require(len(crossings) == n)
    support = doc["support"]
    support["stations"] += 1
    support["public_updates"] += len(watched)
    support["public_changes"] += sum(prices[i] != prices[i - 1] for i in watched)
    support["drops"] += len(drops)
    support["episodes"] += n

    def current(t, due):
        # A later re-entry cannot revive this particular crossing.
        first, stop = bisect_right(times, t), bisect_right(times, due)
        return all(prices[i] <= cap for i in range(first, stop))

    for minutes in MINUTES:
        for mode, policies in doc["minutes"][str(minutes)].items():
            for policy, rows in policies.items():
                events = drops if policy == "drops" else crossings
                row = rows["relay"]
                visits = schedule(row, key, events, policy, mode, minutes, current)
                controls = budget.uniform(len(visits))
                require(len(controls) == len(visits))
                require(visits[-1] == controls[-1] == END)
                check(row, visits)
                check(rows["uniform"], controls)
                rows["matched_stations"] += 1
            policies["conditional"]["checks_saved_vs_drops"] = (
                policies["drops"]["relay"]["visits"]
                - policies["conditional"]["relay"]["visits"]
            )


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
    ref = budget.read()
    require(set(doc) == set(empty()) and doc["credit"] == prior.CREDIT)
    require(
        doc["plan_sha256"] == PLAN_SHA == hashlib.sha256(PLAN.read_bytes()).hexdigest()
    )
    support = doc["support"]
    prior.counts(support, SUPPORT)
    for k in ("episodes", "stations", "drops"):
        require(support[k] == ref[k])
    require(support["public_updates"] >= support["public_changes"] >= support["drops"])
    require(set(doc["minutes"]) == set(map(str, MINUTES)))
    base = len(NOON) * support["stations"]
    for modes in doc["minutes"].values():
        require(set(modes) == set(MODES))
        for mode, policies in modes.items():
            require(set(policies) == set(POLICIES))
            for policy, rows in policies.items():
                conditional = policy == "conditional"
                keys = {"relay", "uniform", "matched_stations"}
                if conditional:
                    keys.add("checks_saved_vs_drops")
                require(set(rows) == keys)
                require(
                    rows["matched_stations"] == support["stations"]
                    and type(rows["matched_stations"]) is int
                )
                row, uniform = rows["relay"], rows["uniform"]
                prior.counts(row, counters(policy))
                prior.counts(uniform, wake.VISITS)
                for result in (row, uniform):
                    wake.check_score(result, support["episodes"])
                require(uniform["visits"] == row["visits"] == base + row["extra"])
                require(
                    row["events"]
                    == support["drops" if policy == "drops" else "episodes"]
                )
                if conditional:
                    require(row["attempts"] == row["events"] + row["retry"])
                    require(row["retry"] <= policies["crossing"]["relay"]["lost"])
                    require(type(rows["checks_saved_vs_drops"]) is int)
                    require(
                        rows["checks_saved_vs_drops"]
                        == policies["drops"]["relay"]["visits"] - row["visits"]
                    )
                else:
                    require(
                        row["attempts"]
                        == row["events"] * (2 if policy == "repeat" else 1)
                    )
                    require(
                        row["lost"]
                        == doc["minutes"]["60"][mode][policy]["relay"]["lost"]
                    )
                require(row["attempts"] == row["delivered"] + row["late"] + row["lost"])
                require(row["delivered"] == row["merged"] + row["extra"])
                require(row["lost"] == 0 or mode != "all")
                require(row["ended"] >= modes["all"][policy]["relay"]["ended"])
                if mode == "message" and policy in ("drops", "crossing"):
                    require(rows == modes["individual"][policy])
            crossing = policies["crossing"]["relay"]
            conditional = policies["conditional"]["relay"]
            require(
                policies["repeat"]["relay"]["ended"]
                <= conditional["ended"]
                <= crossing["ended"]
            )
            require(
                crossing["visits"]
                <= conditional["visits"]
                <= policies["repeat"]["relay"]["visits"]
            )
            require(policies["drops"]["relay"]["ended"] <= crossing["ended"])
            if mode != "individual":
                require(policies["repeat"]["relay"]["lost"] == 2 * crossing["lost"])
                require(conditional["lost"] == crossing["lost"] + conditional["retry"])
                require(conditional["ended"] == crossing["ended"])
    for mode in budget.MODES:
        control = doc["minutes"]["60"][mode]["drops"]
        require(control["uniform"] == ref["modes"][mode]["uniform"])
        require(
            all(
                control["relay"][k] == v
                for k, v in ref["modes"][mode]["signal"].items()
            )
        )
    # The later conditional arm may not change the first three policies.
    original = deepcopy(doc)
    original["plan_sha256"] = ORIGINAL_PLAN
    for modes in original["minutes"].values():
        for policies in modes.values():
            del policies["conditional"]
    require(hashlib.sha256(prior.canonical(original)).hexdigest() == ORIGINAL_PIN)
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
    print(saved["support"])
    print("minutes loss policy attempts lost visits no_update ended uniform_ended")
    for m, modes in saved["minutes"].items():
        for mode, policies in modes.items():
            for policy, result in policies.items():
                row = result["relay"]
                print(
                    m,
                    mode,
                    policy,
                    row["attempts"],
                    row["lost"],
                    row["visits"],
                    row["no_update"],
                    row["ended"],
                    result["uniform"]["ended"],
                )
