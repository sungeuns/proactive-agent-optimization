"""Replay actual 35-day CSV comparison on two first-catalog subsets.

Each 7-day evaluation follows its own 28-day training window. The CSV tool
uses the original local clock labels as KST, normalized integers as KRW,
zero shipping, and available stock. No real offers, messages or devices.
"""

import argparse
import hashlib
import json
from datetime import datetime, timedelta

from tools import lantern_latch_pulse_gap_compare as trial
from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_allowance as allowance
from . import lantern_latch_pulse_gap_coalesce as coalesce
from . import lantern_latch_pulse_gap_rhythm_device as device

base, data, WEEK = device.base, device.data, device.WEEK
trigger, EXTRA = allowance.trigger, allowance.EXTRA
MODES = {name: delay for name, (delay, lost) in trigger.MODES.items() if not lost}
ARMS = ("fixed", "public", "hourly", "trigger", "reserve", "weekly")
FIELDS = ("requests", "within3h", "late", "missed")
COUNTS = ("weeks", "episodes", "signals")
STEM = allowance.STEM + "-device"
FILE = data.source.ROOT / "results/measured" / f"{STEM}.json"
PIN = "7a9d190ac35a103813319994a91a3048972e80cfdeaa43e4b963bda707361ebc"
REFERENCE = [allowance.PIN, coalesce.PIN, data.PIN]
CREDIT = data.CREDIT | {
    "changes": "First 20 selected diesel paths per year. Rolling 35-day CSVs with local wall times labeled KST, integer price proxies, available stock and zero shipping. No real notifications."
}


def inputs(stations, year, week):
    """Rebuild all three files, with the April 7 caps fixed across rolling windows."""
    start = base.START + (week - 4) * WEEK
    stop = start + 5 * WEEK
    opened = datetime(int(year), 4, 14, tzinfo=device.clock.KST) + timedelta(
        weeks=week - 4
    )
    initial, changes = device.interval(stations, start, stop)
    closing, _ = device.interval(stations, stop, stop)
    rows = [trial.journal.HEADER.decode("ascii")]
    for t, sku, before, after in changes:
        stamp = (opened + timedelta(seconds=t)).isoformat()
        rows.append(f"{len(rows)},{stamp},{sku},{before} KRW,{after} KRW")
    raw = ("\n".join(rows) + "\n").encode("ascii")
    caps = {f"P{i:02d}": prices[0] - 20 for i, (_, prices) in enumerate(stations)}
    return (
        len(changes),
        device.app.sheet(initial, opened),
        raw,
        device.app.sheet(closing, opened + timedelta(weeks=5)),
        caps,
    )


def score(requests, episodes, found, quick):
    return {
        "requests": requests,
        "within3h": quick,
        "late": found - quick,
        "missed": episodes - found,
    }


def expected(row, n):
    return score(row["requests"], n, row["found"], row["within3h"])


def weekly(panel, week, signals, episodes, mode):
    """The 6-hour delay is an extension here, outside coalesce's three delays."""
    channel = panel["channels"].get(mode)
    if channel is not None:
        return expected(channel["policies"][coalesce.key(0, True)], len(episodes))
    require(mode == "h6")
    arrivals = coalesce.deliver(
        dict.fromkeys(coalesce.TRAFFIC, 0), signals, week, MODES[mode], False
    )
    checks = coalesce.schedule(arrivals, hold=0, capped=True)
    found, timely = coalesce.seen(episodes, checks)
    return score(len(checks), len(episodes), found, len(timely))


def replay_week(stations, year, week):
    files = inputs(stations, year, week)
    history = [
        t
        for i in range(week - 4, week)
        for t in trigger.rhythm.observations(stations, i)[0][0]
    ]
    hour = device.clock.choose(history, 1)[0] // 3600
    caps = [prices[0] - 20 for _, prices in stations]
    signals = [trigger.receive(raw, caps) for raw in trigger.messages(stations, week)]
    (drops, crossings), episodes = trigger.rhythm.observations(stations, week)
    require([t for t, _ in signals] == sorted(drops))
    require([t for t, valid in signals if valid] == sorted(crossings))
    n = len(episodes)
    p = allowance.blank()
    allowance.score_week(p, week, episodes, signals)
    q = coalesce.blank()
    coalesce.score_week(q, week, signals, episodes)
    controls = {}
    for name, h in (("fixed", 10), ("public", hour)):
        ticks = trigger.rhythm.ticks(week, 1, h, False)
        found, timely = coalesce.seen(episodes, ticks)
        controls[name] = score(len(ticks), n, found, len(timely))
    controls["hourly"] = expected(p["arms"]["hourly"], n)
    outcomes = {}
    for mode, delay in MODES.items():
        actual = trial.compare(*files, delay=delay, wait=0)
        require(actual["status"] == "compare")
        require(all(actual[k] is False for k in ("may_display", "sent", "scheduled")))
        require(actual["delay_seconds"] == delay and actual["weekly_wait_seconds"] == 0)
        require(actual["daily_kst"] == f"{hour:02d}:30")
        require(actual["episodes"] == n and actual["signals"] == len(signals))
        # Only these six schedules were selected here. Other arms have their own plans.
        measured = {k: actual["arms"][k] for k in ARMS}
        require(
            measured
            == controls
            | {
                "trigger": expected(p["daily"][mode], n),
                "reserve": expected(p["arms"][mode], n),
                "weekly": weekly(q, week, signals, episodes, mode),
            }
        )
        outcomes[mode] = measured
    return hour, n, len(signals), outcomes


def panel(year):
    stations = data.sample(year)
    result = dict.fromkeys(COUNTS, 0)
    result["hours"] = [0] * 24
    result["modes"] = {
        mode: {k: dict.fromkeys(FIELDS, 0) for k in ARMS} for mode in MODES
    }
    for week in range(4, 24):
        hour, n, signals, outcomes = replay_week(stations, year, week)
        result["hours"][hour] += 1
        result["weeks"] += 1
        result["episodes"] += n
        result["signals"] += signals
        for mode, arms in outcomes.items():
            for k, row in arms.items():
                for field in FIELDS:
                    result["modes"][mode][k][field] += row[field]
    return result


def totals(doc, mode="now", selected=EXTRA):
    selected = tuple(selected)
    require(mode in MODES and selected and len(set(selected)) == len(selected))
    require(set(selected) <= set(EXTRA))
    panels = [doc["years"][year] for year in selected]
    return {k: sum(p[k] for p in panels) for k in COUNTS} | {
        "arms": {
            k: {f: sum(p["modes"][mode][k][f] for p in panels) for f in FIELDS}
            for k in ARMS
        }
    }


def check(doc):
    require(set(doc) == {"plan", "credit", "reference", "years"})
    require(doc["reference"] == REFERENCE and doc["plan"] == allowance.PLAN_SHA)
    require(doc["credit"] == CREDIT and set(doc["years"]) == set(EXTRA))
    prior, clocks = allowance.read(), data.read()
    for year, p in doc["years"].items():
        ref = allowance.totals(prior, (year,), sample=True)
        history = clocks["panels"][year]["first20"]["rows"]["1"]
        require(set(p) == {*COUNTS, "hours", "modes"} and set(p["modes"]) == set(MODES))
        base.counts({k: p[k] for k in COUNTS}, COUNTS)
        require(p["weeks"] == ref["weeks"] and p["episodes"] == ref["episodes"])
        require(p["signals"] == ref["arms"]["now"]["sent"])
        require(p["hours"] == history["phase_counts"]["public"])
        for mode, arms in p["modes"].items():
            require(set(arms) == set(ARMS))
            n = p["episodes"]
            for row in arms.values():
                base.counts(row, FIELDS)
                require(row["within3h"] + row["late"] + row["missed"] == n)
                require(row["missed"] <= ref["ended"])
            for k, row in (
                ("fixed", history["ok"]["fixed"][10]),
                ("public", history["ok"]["public"]),
            ):
                require(
                    arms[k]
                    == score(
                        history["ok"]["requests"], n, row["found"], row["within3h"]
                    )
                )
            require(arms["hourly"] == expected(ref["arms"]["hourly"], n))
            require(arms["trigger"] == expected(ref["daily"][mode], n))
            require(arms["reserve"] == expected(ref["arms"][mode], n))
            require(p["weeks"] <= arms["weekly"]["requests"] <= p["weeks"] + n)
            require(arms["weekly"]["requests"] <= 15 * p["weeks"])
    return doc


def measure():
    return check(
        {
            "plan": allowance.PLAN_SHA,
            "credit": CREDIT,
            "reference": REFERENCE,
            "years": {year: panel(year) for year in EXTRA},
        }
    )


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    require(hashlib.sha256(raw).hexdigest() == PIN and raw == base.canonical(doc))
    return check(doc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--measure", action="store_true")
    group.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.measure:
        result = measure()
        with FILE.open("xb") as stream:
            stream.write(base.canonical(result))
        print(hashlib.sha256(FILE.read_bytes()).hexdigest())
    else:
        result = read()
        if args.replay:
            require(measure() == result)
    for mode in MODES:
        print(mode, totals(result, mode))
