"""Replay missed changes through a separate, reliable scheduled recovery path.

The alert channel can fail for a day. Detection, historical completeness, fallback
availability, and successful catalog reads are assumptions, not measured uptime.
"""

import argparse
import hashlib
import json
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context

from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_coalesce as coalesce

trigger, rhythm, field = coalesce.trigger, coalesce.rhythm, coalesce.field
MAIN, EXTRA, YEARS = coalesce.MAIN, coalesce.EXTRA, coalesce.YEARS
base, source, DAY, WEEK = coalesce.base, coalesce.source, coalesce.DAY, coalesce.WEEK
STEM = field.STEM + "-recovery"
PLAN = source.ROOT / "research" / f"{STEM}-plan.ko.md"
FILE = source.ROOT / "results/measured" / f"{STEM}.json"
PLAN_SHA = "8ac4ec8aa73ce646e3e009d00e01c70ff7121eb3d8d25b89896a7fbdc9e0d276"
PIN = "2efeee16d78568692cb68244976e23bd89c9045266b71004dcfea5260910c236"
CREDIT = coalesce.CREDIT | {
    "changes": "French diesel replay with simulated missed frames on outage days and ideal independent recovery. No observed delivery reliability or real alerts."
}
PERIODS = ("clean", "none", 1, 2, 3, 6, 24)
DELAYS = (0, 10, 60)
BAD_DAYS = sum(d % 5 == 2 for d in range(28, 168))
COUNTS = coalesce.COUNTS
FIELDS = (
    *coalesce.FIELDS,
    "clean_within3h",
    "both_clean",
    "sent",
    "lost",
    "repeated",
    "irrelevant_repeated",
    "batches",
    "wait_seconds",
    "max_wait",
    "lag_over3h",
    "late_signals",
)


def blank():
    return {
        "counts": dict.fromkeys(COUNTS, 0),
        "rows": {
            str(d): {str(p): dict.fromkeys(FIELDS, 0) for p in PERIODS} for d in DELAYS
        },
    }


def recover(row, signals, week, period, delay, batches):
    """Use ordinary receipt days. Flush missed [start,end) arrivals at end.

    The supplied batch set spans a whole catalog across weeks, so late prior-week
    frames and new frames flushed at the same instant only count as one batch.
    """
    arrivals = []
    row["sent"] += len(signals)
    for t, eligible in signals:
        at = t + delay * 60
        if period != "clean" and (week * 7 + at // DAY) % 5 == 2:
            row["lost"] += 1
            if period == "none":
                continue
            step = period * 3600
            wait = step - at % step
            at += wait
            batches.add(week * WEEK + at)
            row["repeated"] += 1
            row["irrelevant_repeated"] += not eligible
            row["wait_seconds"] += wait
            row["max_wait"] = max(row["max_wait"], wait)
            row["lag_over3h"] += at - t > 10800
        if at >= WEEK:
            row["late_signals"] += 1
        elif eligible:
            arrivals.append(at)
    # Receipts can coincide with the first ordinary frame after an outage.
    return coalesce.schedule(sorted(arrivals))


def batch(panel, stations):
    require(1 <= len(stations) <= 20)
    caps = [prices[0] - 20 for _, prices in stations]
    c = panel["counts"]
    c["stations"] += len(stations)
    c["catalogs"] += 1
    batches = {(d, p): set() for d in DELAYS for p in PERIODS}
    for week in range(4, 24):
        (_, crossings), episodes = rhythm.observations(stations, week)
        signals = [
            trigger.receive(raw, caps) for raw in trigger.messages(stations, week)
        ]
        require([t for t, valid in signals if valid] == sorted(crossings))
        c["weeks"] += 1
        c["episodes"] += len(episodes)
        close = sum(end > WEEK for _, end, *_ in episodes)
        c["close"] += close
        c["ended"] += len(episodes) - close
        _, hourly = coalesce.seen(episodes, trigger.HOURLY)
        c["hourly_requests"] += len(trigger.HOURLY)
        c["hourly_within3h"] += len(hourly)
        for d in DELAYS:
            for period in PERIODS:
                row = panel["rows"][str(d)][str(period)]
                checks = recover(row, signals, week, period, d, batches[d, period])
                found, timely = coalesce.seen(episodes, checks)
                if period == "clean":
                    clean = timely
                row["found"] += found
                row["within3h"] += len(timely)
                row["both_within3h"] += len(hourly & timely)
                row["clean_within3h"] += len(clean)
                row["both_clean"] += len(clean & timely)
                row["requests"] += len(checks)
    for (d, p), seen in batches.items():
        panel["rows"][str(d)][str(p)]["batches"] += len(seen)


def panel(year):
    support = dict.fromkeys(field.SUPPORT, 0)
    result = blank()
    group = []
    for times, raw in field.histories(year, YEARS[year], support):
        prices = (
            rhythm.holdout.normalize(raw)
            if year in ("2018", "2019", "2020", "2021")
            else raw
        )
        group.append((times, prices))
        if len(group) == 20:
            batch(result, group)
            group = []
    if group:
        batch(result, group)
    require(result["counts"]["stations"] == support["selected"])
    return result


def totals(doc, period=2, delay=0, selected=MAIN):
    """Period in hours or 'clean'/'none'. Delay in minutes. Waits in seconds."""
    panels = [doc["panels"][year] for year in selected]
    rows = [p["rows"][str(delay)][str(period)] for p in panels]
    r = {k: sum(p["counts"][k] for p in panels) for k in COUNTS}
    for k in FIELDS:
        r[k] = (max if k == "max_wait" else sum)(row[k] for row in rows)
    r["late"] = r["found"] - r["within3h"]
    r["missed"] = r["episodes"] - r["found"]
    r["late_or_missed"] = r["late"] + r["missed"]
    r["hourly_only"] = r["hourly_within3h"] - r["both_within3h"]
    r["policy_only"] = r["within3h"] - r["both_within3h"]
    r["clean_only"] = r["clean_within3h"] - r["both_clean"]
    r["recovery_only"] = r["within3h"] - r["both_clean"]
    r["received"] = r["sent"] - r["lost"] + r["repeated"]
    for k in ("sent", "repeated", "received"):
        r[k + "_bytes"] = 16 * r[k]
    r["wire_bytes"] = r["sent_bytes"] + r["repeated_bytes"]
    r["mean_wait"] = r["wait_seconds"] / r["repeated"] if r["repeated"] else None
    r["mean_lag"] = r["mean_wait"] + 60 * delay if r["repeated"] else None
    r["max_lag"] = r["max_wait"] + 60 * delay if r["repeated"] else None
    r["backup_checks"] = (
        r["catalogs"] * BAD_DAYS * (24 // period) if type(period) is int else 0
    )
    r["empty_checks"] = r["backup_checks"] - r["batches"]
    r["total_checks"] = r["requests"] + r["backup_checks"]
    sufficient = 100 * r["both_within3h"] >= 95 * r["hourly_within3h"]
    r["paired_target"] = sufficient and 10 * r["requests"] <= r["hourly_requests"]
    r["all_checks_target"] = (
        sufficient and 10 * r["total_checks"] <= r["hourly_requests"]
    )
    return r


def check(doc):
    require(set(doc) == {"credit", "plan", "reference", "panels"})
    require(doc["credit"] == CREDIT and doc["reference"] == coalesce.PIN)
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == PLAN_SHA == doc["plan"])
    require(doc["panels"].keys() == YEARS.keys())
    previous = coalesce.read()
    for year, p in doc["panels"].items():
        require(
            set(p) == {"counts", "rows"} and set(p["rows"]) == set(map(str, DELAYS))
        )
        c = p["counts"]
        base.counts(c, COUNTS)
        require(c == previous["panels"][year]["counts"])
        for d in DELAYS:
            sweep = p["rows"][str(d)]
            require(set(sweep) == set(map(str, PERIODS)))
            for period in PERIODS:
                r = sweep[str(period)]
                base.counts(r, FIELDS)
                ref = coalesce.totals(previous, d, 0, period != "clean", True, (year,))
                for k in ("sent", "lost"):
                    require(r[k] == ref[k])
                require(c["weeks"] <= r["requests"] <= 15 * c["weeks"])
                require(c["close"] <= r["found"] <= c["episodes"])
                require(r["within3h"] <= r["found"])
                require(r["clean_within3h"] == sweep["clean"]["within3h"])
                for other, both in (
                    (c["hourly_within3h"], r["both_within3h"]),
                    (r["clean_within3h"], r["both_clean"]),
                ):
                    require(
                        both <= min(other, r["within3h"])
                        and other + r["within3h"] - both <= c["episodes"]
                    )
                if period in ("clean", "none"):
                    for k in (*coalesce.FIELDS, "late_signals"):
                        require(r[k] == ref[k])
                    require(not any(r[k] for k in ("repeated", "batches", "max_wait")))
                    if period == "clean":
                        require(r["both_clean"] == r["within3h"])
                else:
                    require(r["repeated"] == r["lost"])
                    require(r["batches"] <= c["catalogs"] * BAD_DAYS * (24 // period))
                    require(r["max_wait"] <= period * 3600)
                    if period * 3600 + d * 60 <= 10800:
                        require(r["lag_over3h"] == 0)
                require(r["batches"] <= r["repeated"])
                require(r["lag_over3h"] <= r["repeated"])
                require(r["irrelevant_repeated"] <= r["repeated"])
                require(
                    r["repeated"] <= r["wait_seconds"] <= r["max_wait"] * r["repeated"]
                )
                require(r["late_signals"] <= r["sent"] - r["lost"] + r["repeated"])
    return doc


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    require(hashlib.sha256(raw).hexdigest() == PIN and raw == base.canonical(doc))
    return check(doc)


def measure():
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == PLAN_SHA)
    with ProcessPoolExecutor(3, mp_context=get_context("spawn")) as pool:
        panels = dict(zip(YEARS, pool.map(panel, YEARS), strict=True))
    return check(
        {
            "plan": PLAN_SHA,
            "credit": CREDIT,
            "reference": coalesce.PIN,
            "panels": panels,
        }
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
        print(totals(data, selected=years))
