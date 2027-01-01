"""Give timer controls the realized per-station cost of every attempted hint."""

import argparse
import hashlib
import json
from bisect import bisect_right
from xml.etree import ElementTree
from zipfile import ZipFile

from tools.sale_times import require, unique

from . import lantern_latch_pulse_relay_field as relay

budget, clock, wake = relay.budget, relay.clock, relay.wake
prior, source = relay.prior, relay.source
START, END = relay.START, relay.END
OUT = relay.OUT.with_name("lantern-latch-pulse-relay-budget.json")
PLAN = relay.PLAN.with_name("lantern-latch-pulse-relay-budget-plan.ko.md")
PLAN_SHA = "05cd5222d197740b72af275d27e49a99f8c0bd630bc21e1477dfcc06c1a7c5fa"
PIN = "e785927398cba3d8c19738ef0a3ecd9279afc79d900040712319de8142fb22f3"
MODES = ("individual", "message")
COSTS = (0, 1, 5, 10)
CONTROLS = ("uniform", "evening", "best")
DIFF = ("relay_fewer", "tied", "relay_more", "gained", "lost")
LIMIT = len(budget.NOON) + budget.DAYS * len(budget.SLOTS)
EXTRA_MINUTES = (
    3 * 60,
    21 * 60,
    *(h * 60 for h in range(1, 24) if h not in (*budget.SLOTS, 3, 12, 21)),
    *range(30, 1440, 60),
    *range(15, 1440, 30),
)


def evening(n):
    require(
        type(n) is int
        and len(budget.NOON) <= n <= LIMIT + len(EXTRA_MINUTES) * budget.DAYS
    )
    visits = budget.evening(min(n, LIMIT))
    remaining = n - len(visits)
    for minute in EXTRA_MINUTES:
        if not remaining:
            break
        k = min(remaining, budget.DAYS)
        for i in range(k):
            day = (2 * i + 1) * budget.DAYS // (2 * k)
            visits.append(START + day * source.DAY + minute * 60)
        remaining -= k
    return sorted(visits)


def empty():
    return {
        "credit": prior.CREDIT,
        "plan_sha256": PLAN_SHA,
        "stations": 0,
        "episodes": 0,
        "minutes": {
            str(m): {
                mode: {
                    "relay": dict.fromkeys(relay.counters("conditional"), 0),
                    "costs": {
                        str(k): {
                            name: dict.fromkeys(wake.VISITS + DIFF, 0)
                            for name in CONTROLS
                        }
                        for k in COSTS
                    },
                }
                for mode in MODES
            }
            for m in relay.MINUTES
        },
    }


def timers(n, check):
    scores = {}
    for name, schedule in (("uniform", budget.uniform), ("evening", evening)):
        visits = schedule(n)
        require(len(visits) == n and sorted(set(visits)) == visits)
        require(START < visits[0] and visits[-1] == END)
        score = dict.fromkeys(wake.VISITS, 0)
        check(score, visits)
        scores[name] = score
    scores["best"] = min(scores.values(), key=lambda row: row["ended"])
    return scores


def add(target, score, relay_ended):
    for field in wake.VISITS:
        target[field] += score[field]
    delta = score["ended"] - relay_ended
    target["relay_fewer"] += delta > 0
    target["tied"] += delta == 0
    target["relay_more"] += delta < 0
    target["gained"] += max(0, delta)
    target["lost"] += max(0, -delta)


def replay_station(doc, key, times, prices):
    episodes, _, check = clock.window(times, prices, START, END)
    cap = prices[0] - 20
    indices = range(bisect_right(times, START), bisect_right(times, END))
    events = [times[i] for i in indices if prices[i - 1] > cap >= prices[i]]
    require(len(events) == episodes)
    doc["episodes"] += episodes
    doc["stations"] += 1

    def current(t, due):
        return all(
            p <= cap for p in prices[bisect_right(times, t) : bisect_right(times, due)]
        )

    cache = {}
    for minutes, modes in doc["minutes"].items():
        for mode, arm in modes.items():
            score = dict.fromkeys(relay.counters("conditional"), 0)
            visits = relay.schedule(
                score, key, events, "conditional", mode, int(minutes), current
            )
            check(score, visits)
            for field, count in score.items():
                arm["relay"][field] += count
            for k in COSTS:
                n = score["visits"] + k * score["attempts"]
                if n not in cache:
                    cache[n] = timers(n, check)
                for name, comparison in cache[n].items():
                    add(arm["costs"][str(k)][name], comparison, score["ended"])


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
    ref = relay.read()
    require(set(doc) == set(empty()) and doc["credit"] == prior.CREDIT)
    require(
        doc["plan_sha256"] == PLAN_SHA == hashlib.sha256(PLAN.read_bytes()).hexdigest()
    )
    for field in ("episodes", "stations"):
        require(type(doc[field]) is int and doc[field] == ref["support"][field])
    require(set(doc["minutes"]) == set(map(str, relay.MINUTES)))
    for m, modes in doc["minutes"].items():
        require(set(modes) == set(MODES))
        for mode, arm in modes.items():
            base = ref["minutes"][m][mode]["conditional"]
            require(set(arm) == {"relay", "costs"})
            score = arm["relay"]
            prior.counts(score, relay.counters("conditional"))
            require(score == base["relay"])
            require(set(arm["costs"]) == set(map(str, COSTS)))
            for k, controls in arm["costs"].items():
                require(set(controls) == set(CONTROLS))
                for name, row in controls.items():
                    prior.counts(row, wake.VISITS + DIFF)
                    wake.check_score(row, doc["episodes"])
                    require(
                        row["visits"] == score["visits"] + int(k) * score["attempts"]
                    )
                    require(
                        row["relay_fewer"] + row["relay_more"] + row["tied"]
                        == doc["stations"]
                    )
                    require(
                        row["ended"] - score["ended"] == row["gained"] - row["lost"]
                    )
                    require(row["relay_fewer"] <= row["gained"] <= row["ended"])
                    require(row["relay_more"] <= row["lost"] <= score["ended"])
                    if k == "0" and name == "uniform":
                        require({v: row[v] for v in wake.VISITS} == base["uniform"])
                    best = controls["best"]
                    require(best["ended"] <= row["ended"])
                    require(best["relay_fewer"] <= row["relay_fewer"])
                    require(best["relay_more"] >= row["relay_more"])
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
    print("lag loss k policy checks missed relay_missed fewer tied more tenfold")
    for m, modes in saved["minutes"].items():
        for mode, arm in modes.items():
            missed = arm["relay"]["ended"]
            for k in COSTS:
                for name in CONTROLS:
                    row = arm["costs"][str(k)][name]
                    print(
                        m,
                        mode,
                        k,
                        name,
                        row["visits"],
                        row["ended"],
                        missed,
                        row["relay_fewer"],
                        row["tied"],
                        row["relay_more"],
                        row["ended"] >= 10 * missed,
                    )
