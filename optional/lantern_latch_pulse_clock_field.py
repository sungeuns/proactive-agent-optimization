"""Pick one check hour on the first 56 days, then replay the next 112 days."""

import argparse
import hashlib
import json
from bisect import bisect_right
from xml.etree import ElementTree
from zipfile import ZipFile

from tools.sale_times import require, unique

from . import lantern_latch_pulse_wake_field as wake

prior, source = wake.prior, wake.source
START, END = wake.START, wake.END
SPLIT = START + 56 * source.DAY
OUT = wake.OUT.with_name("lantern-latch-pulse-clock-field.json")
PLAN = wake.PLAN.with_name("lantern-latch-pulse-clock-field-plan.ko.md")
PLAN_SHA = "6532f39b7ab6c0521e87a2d4ea9057ff6a0fd9315a660b908be6faba645e3bc3"
PIN = "13ea3a9418e99824b41e49890d9a5a8ad078d3c1810f47941a2ada2bbeb55b27"
HOURS = tuple(map(str, range(24)))
TIMERS = ("daily", "noon", "chosen")


def timer(begin, end, hour, step=24):
    """The opening check is complete. Include one closing check even off-cycle."""
    first = begin + 3600 * (hour or step)
    return tuple(range(first, end, step * 3600)) + (end,)


TRAIN = {h: timer(START, SPLIT, int(h)) for h in HOURS}


def choose(rows):
    return min(range(24), key=lambda hour: (rows[str(hour)]["ended"], hour))


def timers(chosen):
    return {
        "daily": timer(SPLIT, END, 0),
        "noon": timer(SPLIT, END, 12),
        "chosen": timer(SPLIT, END, chosen),
        "six": timer(SPLIT, END, 0, 6),
    }


def empty():
    return {
        "credit": prior.CREDIT,
        "plan_sha256": PLAN_SHA,
        "stations": 0,
        "train_episodes": 0,
        "test_episodes": 0,
        "test_drops": 0,
        "chosen_hour": None,
        "train": {h: dict.fromkeys(wake.VISITS, 0) for h in HOURS},
        "fixed": {key: dict.fromkeys(wake.VISITS, 0) for key in (*TIMERS, "six")},
        "plus": {
            key: {
                mode: dict.fromkeys(wake.VISITS + wake.SIGNALS, 0)
                for mode in wake.LOSSES
            }
            for key in TIMERS
        },
    }


def window(times, prices, begin, end):
    """Keep the opening quote's actual age and the original enrollment cap."""
    first = bisect_right(times, begin) - 1
    last = bisect_right(times, end)
    require(0 <= first < last and len(times) == len(prices))
    cap = prices[0] - 20
    stamps, amounts = times[first:last], prices[first:last]
    latest = [-1]
    episodes = 0
    drops = []
    for i in range(1, len(stamps)):
        before, now = amounts[i - 1], amounts[i]
        if now < before:
            drops.append(stamps[i])
        if before > cap >= now:
            latest.append(i)
            episodes += 1
        else:
            latest.append(-1 if now > cap else latest[-1])
    # Shift both quotes and checks by the same offset for wake.score's fixed
    # opening instant. Drop timestamps stay absolute for stable loss keys.
    offset = begin - START
    normalized = [t - offset for t in stamps]

    def check(row, visits):
        ticks = (t - offset for t in visits) if offset else visits
        wake.score(row, tuple(ticks), normalized, amounts, cap, latest, episodes)

    return episodes, drops, check


def replay(samples):
    samples = tuple(samples)
    doc = empty()
    for _, times, prices in samples:
        doc["stations"] += 1
        n, _, check = window(times, prices, START, SPLIT)
        doc["train_episodes"] += n
        for hour, visits in TRAIN.items():
            check(doc["train"][hour], visits)
    doc["chosen_hour"] = choose(doc["train"])
    schedules = timers(doc["chosen_hour"])
    for key, times, prices in samples:
        n, drops, check = window(times, prices, SPLIT, END)
        doc["test_episodes"] += n
        doc["test_drops"] += len(drops)
        received = {
            "all": drops,
            "individual": [t for t in drops if not wake.omit(f"{key}:{t}")],
            "station": [] if wake.omit(key) else drops,
        }
        for name, visits in schedules.items():
            check(doc["fixed"][name], visits)
            if name in TIMERS:
                for mode, kept in received.items():
                    row = doc["plus"][name][mode]
                    check(row, wake.schedule(row, visits, drops, kept, 1))
    return doc


def report():
    path = source.ARCHIVE
    require(hashlib.sha256(path.read_bytes()).hexdigest() == source.DIGEST)
    samples = []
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
                        samples.append((key, *sample))
            station.clear()
    return replay(samples)


def validate(doc):
    ref = wake.read()
    require(set(doc) == set(empty()) and doc["credit"] == prior.CREDIT)
    require(
        doc["plan_sha256"] == PLAN_SHA == hashlib.sha256(PLAN.read_bytes()).hexdigest()
    )
    for key in (
        "stations",
        "train_episodes",
        "test_episodes",
        "test_drops",
        "chosen_hour",
    ):
        require(type(doc[key]) is int and doc[key] >= 0)
    stations = doc["stations"]
    require(stations == ref["support"]["selected"])
    require(doc["train_episodes"] + doc["test_episodes"] == ref["episodes"])
    require(doc["test_episodes"] <= doc["test_drops"] <= ref["drops"])
    require(set(doc["train"]) == set(HOURS))
    for h, row in doc["train"].items():
        prior.counts(row, wake.VISITS)
        wake.check_score(row, doc["train_episodes"])
        require(row["visits"] == stations * len(TRAIN[h]))
    require(doc["chosen_hour"] == choose(doc["train"]))
    schedules = timers(doc["chosen_hour"])
    require(set(doc["fixed"]) == set(schedules))
    for name, row in doc["fixed"].items():
        prior.counts(row, wake.VISITS)
        wake.check_score(row, doc["test_episodes"])
        require(row["visits"] == stations * len(schedules[name]))
    for field in wake.VISITS:
        require(
            doc["train"]["0"][field] + doc["fixed"]["daily"][field]
            == ref["fixed"]["daily"][field]
        )
    require(set(doc["plus"]) == set(TIMERS))
    for name, modes in doc["plus"].items():
        fixed = doc["fixed"][name]
        require(set(modes) == set(wake.LOSSES))
        for mode, row in modes.items():
            prior.counts(row, wake.VISITS + wake.SIGNALS)
            wake.check_score(row, doc["test_episodes"])
            require(sum(row[k] for k in wake.SIGNALS) == doc["test_drops"])
            require(row["visits"] == fixed["visits"] + row["extra"])
            require(modes["all"]["ended"] <= row["ended"] <= fixed["ended"])
            require(mode != "all" or row["lost"] == 0)
            for field in ("lost", "late"):
                require(row[field] == doc["plus"]["daily"][mode][field])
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
        "hour",
        saved["chosen_hour"],
        "test episodes",
        saved["test_episodes"],
        "drops",
        saved["test_drops"],
    )
    print("policy visits active ended extra")
    for name, row in saved["fixed"].items():
        print(name, row["visits"], row["active"], row["ended"], 0)
        for mode, item in saved["plus"].get(name, {}).items():
            print(
                f"{name}+{mode}",
                item["visits"],
                item["active"],
                item["ended"],
                item["extra"],
            )
