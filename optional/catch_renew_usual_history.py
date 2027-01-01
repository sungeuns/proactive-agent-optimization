"""Test a private seven-day price rule on historical daily seller quotes."""

import argparse
import gzip
import json
import subprocess
from collections import defaultdict
from datetime import date
from hashlib import sha256
from itertools import groupby, pairwise
from pathlib import Path

from . import patrol_history as source

ROOT = source.ROOT
OUT = ROOT / "results/measured/catch-renew-usual-history.json"
PLAN = ROOT / "research/catch-renew-usual-history-plan.ko.md"
PLAN_SHA = "43ec5d3a341b8136a4c09a80177abca743aa910bdecbdf6350b8327c76617d55"
READER_SHA = "7c04205804717aa4f0f89b71a6413644e440a8dc5b6238afc14d1a73ec2933f0"
DAILY = "38aa58ae01808e6a3c1cd03429d2b408469ec59cf6e12b1a57bc2e79e7aeeb16"
PIN = "a3bdc8aa75dc29c1db3d08542ddba8ee8dc749a5ce8f52ae5710ba048d9d68de"
RULES = ("previous", "minimum", "third", "median", "mean", "all")
POLICIES = (
    "cap95drop5",
    "cap95drop1",
    "cap95drop10",
    "cap100drop5",
    "cap50usdDrop2usd",
)
PARTIAL = ("yes", "no", "unknown")
INCIDENCE = ("entered", "qualified", "previousFalse", "previousMiss", "reversal")
CALENDAR = (
    "products",
    "missingProduct",
    "offHour",
    "sampled",
    "invalidRows",
    "validRows",
    "watches",
    "tooEarly",
    "noPrevious",
    "gaps",
    "complete",
    "contiguous",
)
BYTES = ("previousAndCurrent", "thirdIncluded", "allEight", "currentOnly")
COST = ("tp", "fp", "fn", "tn")


def need(ok):
    if not ok:
        raise ValueError("Inconsistent daily price replay")


def credit():
    need(
        source.digest(Path(source.__file__)) == READER_SHA
        and source.digest(PLAN) == PLAN_SHA
    )
    return {
        "archive": source.ZIP_SHA,
        "reader": READER_SHA,
        "daily": DAILY,
        "plan": PLAN_SHA,
        "datesUTC": {str(k): list(v) for k, v in source.WINDOWS.items()},
        "credit": source.CREDIT
        | {
            "changes": "Aggregated simulated 5-of-7 choices at UTC hour 00, using daily seller totals. No product, seller or quote rows distributed."
        },
    }


def report():
    return {
        "calendar": dict.fromkeys(CALENDAR, 0),
        "bytes": dict.fromkeys(BYTES, 0),
        "policies": {
            p: {
                "counts": dict.fromkeys(INCIDENCE, 0),
                "products": dict.fromkeys(INCIDENCE, 0),
                "maxPerProduct": dict.fromkeys(INCIDENCE, 0),
                "qualifyingDays": [0] * 8,
                "missing": dict.fromkeys(PARTIAL, 0),
                "oneHidden": dict.fromkeys(
                    ("yes", "no", "unknownTrue", "unknownFalse"), 0
                ),
                "rules": {r: dict.fromkeys(COST, 0) for r in RULES},
            }
            for p in POLICIES
        },
    }


def policies(initial):
    """Freeze a budget and whole-cent minimum before observing later prices."""
    cap = initial * 95 // 100
    drop = (initial * 5 + 99) // 100
    return (
        (cap, drop),
        (cap, (initial + 99) // 100),
        (cap, (initial * 10 + 99) // 100),
        (initial, drop),
        (5000, 200),
    )


def bounds(prior):
    """Fifth highest and third lowest among observed values, including ties."""
    need(
        len(prior) == 7 and all(x is None or (type(x) is int and x > 0) for x in prior)
    )
    ranked = sorted(x for x in prior if x is not None)
    return (
        ranked[-5] if len(ranked) >= 5 else None,
        ranked[2] if len(ranked) >= 3 else None,
    )


def decide(pair, floor):
    low, high = pair
    need(type(floor) is int and floor > 0)
    need(all(x is None or (type(x) is int and x > 0) for x in pair))
    need(low is None or high is None or low <= high)
    if low is not None and low >= floor:
        return "yes"
    if high is not None and high < floor:
        return "no"
    return "unknown"


def assess(prior, floor):
    """Cross-check two compact bounds against counts over all known days."""
    above = sum(x is not None and x >= floor for x in prior)
    if above >= 5:
        answer = "yes"
    elif above + prior.count(None) < 5:
        answer = "no"
    else:
        answer = "unknown"
    need(decide(bounds(prior), floor) == answer)
    return answer


def choices(prior, floor):
    ranks = sorted(prior)
    return {
        "previous": prior[-1] >= floor,
        "minimum": ranks[0] >= floor,
        "third": ranks[2] >= floor,
        "median": ranks[3] >= floor,
        "mean": sum(prior) >= 7 * floor,
        "all": sum(x >= floor for x in prior) >= 5,
    }


def score(r, prior, now, drop):
    floor = now + drop
    if None in prior:
        r["missing"][assess(prior, floor)] += 1
        return
    flags = choices(prior, floor)
    truth = flags["all"]
    c = r["counts"]
    c["entered"] += 1
    c["qualified"] += truth
    c["previousFalse"] += flags["previous"] and not truth
    c["previousMiss"] += truth and not flags["previous"]
    c["reversal"] += flags["previous"] and sum(x <= now for x in prior) >= 5
    r["qualifyingDays"][sum(x >= floor for x in prior)] += 1
    for method, predicted in flags.items():
        r["rules"][method][
            ("t" if predicted == truth else "f") + ("p" if predicted else "n")
        ] += 1
    for j in range(6):
        reduced = prior[:j] + (None,) + prior[j + 1 :]
        label = assess(reduced, floor)
        if label == "unknown":
            label += str(truth)
        else:
            need((label == "yes") == truth)
        r["oneHidden"][label] += 1


def payload(prior, now):
    """Lengths of compact ASCII JSON integer arrays, including brackets."""
    lengths = [len(str(x)) for x in prior]
    last = len(str(now))
    pair = last + lengths[-1] + 3
    return (
        pair,
        pair + len(str(sorted(prior)[2])) + 1,
        sum(lengths) + last + 9,
        last + 2,
    )


def panel(out, raw, bounds):
    lo, hi = bounds
    c = out["calendar"]
    c["products"] += 1
    serial = defaultdict(dict)
    for day in range(lo, hi + 1):
        if day not in raw:
            c["missingProduct"] += 1
            continue
        stamp, board, _ = raw[day]
        if stamp % 86400 >= 3600:
            c["offHour"] += 1
            continue
        c["sampled"] += 1
        for key, q in board.items():
            if not isinstance(q, tuple):
                c["invalidRows"] += 1
                continue
            c["validRows"] += 1
            serial[(key, *q[2:])][day] = q[0] + q[1]
    rows = tuple(out["policies"].values())
    before = [p["counts"].copy() for p in rows]
    for series in serial.values():
        c["watches"] += 1
        reg = next(iter(series))
        settings = list(zip(rows, policies(series[reg]), strict=True))
        last_full = None
        for day, total in series.items():
            if day < reg + 7:
                c["tooEarly"] += 1
                continue
            yesterday = series.get(day - 1)
            if yesterday is None:
                c["noPrevious"] += 1
                continue
            prior = tuple(series.get(j) for j in range(day - 7, day))
            if None in prior:
                c["gaps"] += 1
            else:
                c["complete"] += 1
                c["contiguous"] += last_full == day - 1
                last_full = day
                for key, n in zip(BYTES, payload(prior, total), strict=True):
                    out["bytes"][key] += n
            if yesterday > total:
                for row, (cap, drop) in settings:
                    if total <= cap < yesterday:
                        score(row, prior, total, drop)
    for p, old in zip(rows, before, strict=True):
        for key, val in old.items():
            delta = p["counts"][key] - val
            p["products"][key] += delta > 0
            p["maxPerProduct"][key] = max(p["maxPerProduct"][key], delta)


def measure(stream):
    output = {"source": credit(), "panels": {str(k): report() for k in source.WINDOWS}}
    windows = {
        str(k): tuple((date.fromisoformat(d) - source.DAY0).days for d in dates)
        for k, dates in source.WINDOWS.items()
    }
    digest = sha256()
    seen = set()

    def records():
        for line in stream:
            digest.update(line)
            yield line.rstrip(b"\n").split(b"\t")

    for key, lines in groupby(records(), lambda r: (r[0], r[1])):
        need(key not in seen)
        seen.add(key)
        if key[0] == b"#":
            continue
        label = key[0].decode()
        panel(output["panels"][label], source.parse(lines), windows[label])
    need(digest.hexdigest() == DAILY)
    return output


def replay():
    need(source.digest(source.SOURCE) == source.ZIP_SHA)
    with (
        subprocess.Popen(
            [
                "tar",
                "--use-compress-program=pigz -p 1",
                "-xOf",
                source.SOURCE,
                "crawl1.txt",
                "crawl2.txt",
            ],
            stdout=subprocess.PIPE,
        ) as archive,
        subprocess.Popen(
            ["mawk", source.SAMPLE], stdin=archive.stdout, stdout=subprocess.PIPE
        ) as daily,
    ):
        archive.stdout.close()
        with daily.stdout as stream:
            output = measure(stream)
        need(daily.wait() == archive.wait() == 0)
    return output


def counts(row, keys):
    need(set(row) == set(keys) and all(type(n) is int and n >= 0 for n in row.values()))


def check_policy(p, calendar):
    need(set(p) == set(report()["policies"][POLICIES[0]]))
    for k in ("counts", "products", "maxPerProduct"):
        counts(p[k], INCIDENCE)
    c = p["counts"]
    n, h = c["entered"], c["qualified"]
    need(h <= n <= calendar["complete"])
    for k, value in c.items():
        prods, peak = p["products"][k], p["maxPerProduct"][k]
        need(
            prods <= calendar["products"] and max(prods, peak) <= value <= prods * peak
        )
    hist = p["qualifyingDays"]
    need(len(hist) == 8 and all(type(x) is int and x >= 0 for x in hist))
    need(sum(hist) == n and sum(hist[5:]) == h)
    counts(p["missing"], PARTIAL)
    need(sum(p["missing"].values()) <= calendar["gaps"])
    hidden = p["oneHidden"]
    counts(hidden, ("yes", "no", "unknownTrue", "unknownFalse"))
    need(hidden["yes"] + hidden["unknownTrue"] == 6 * h)
    need(hidden["no"] + hidden["unknownFalse"] == 6 * (n - h))
    need(4 * hist[5] <= hidden["unknownTrue"] <= 5 * hist[5])
    need(2 * hist[4] <= hidden["unknownFalse"] <= 3 * hist[4])
    rules = p["rules"]
    need(set(rules) == set(RULES))
    for r in rules.values():
        counts(r, COST)
        need(r["tp"] + r["fn"] == h and r["fp"] + r["tn"] == n - h)
    need(
        rules["all"] == rules["third"]
        and not (rules["all"]["fp"] or rules["all"]["fn"])
    )
    need(not rules["median"]["fn"] and rules["median"]["fp"] == hist[4])
    need(not rules["minimum"]["fp"] and rules["minimum"]["tp"] == hist[7])
    need(
        c["reversal"] <= rules["previous"]["fp"] == c["previousFalse"] <= sum(hist[1:5])
    )
    need(c["reversal"] <= sum(hist[1:3]))
    need(c["previousMiss"] == rules["previous"]["fn"] <= sum(hist[5:7]))


def validate(x):
    need(set(x) == {"source", "panels"} and x["source"] == credit())
    need(set(x["panels"]) == {"1", "2"})
    for run, item in x["panels"].items():
        need(set(item) == set(report()))
        c = item["calendar"]
        counts(c, CALENDAR)
        lo, hi = map(date.fromisoformat, source.WINDOWS[int(run)])
        need(c["products"] == {"1": 1180, "2": 987}[run])
        need(
            c["products"] * ((hi - lo).days + 1)
            == c["sampled"] + c["missingProduct"] + c["offHour"]
        )
        need(
            c["validRows"]
            == sum(c[k] for k in ("tooEarly", "noPrevious", "gaps", "complete"))
        )
        need(c["watches"] <= c["tooEarly"] <= 7 * c["watches"])
        need(c["contiguous"] <= c["complete"])
        b = item["bytes"]
        counts(b, BYTES)
        need(
            b["currentOnly"]
            < b["previousAndCurrent"]
            < b["thirdIncluded"]
            < b["allEight"]
        )
        policies = item["policies"]
        need(set(policies) == set(POLICIES))
        for p in policies.values():
            check_policy(p, c)
        tight = [policies[k] for k in ("cap95drop1", "cap95drop5", "cap95drop10")]
        for row, next_row in pairwise(tight):
            need(row["counts"]["entered"] == next_row["counts"]["entered"])
            need(sum(row["missing"].values()) == sum(next_row["missing"].values()))
            need(row["missing"]["yes"] >= next_row["missing"]["yes"])
            need(row["missing"]["no"] <= next_row["missing"]["no"])
            for name, r in row["rules"].items():
                q = next_row["rules"][name]
                need(r["tp"] >= q["tp"] and r["tn"] <= q["tn"])
                need(r["tp"] + r["fp"] >= q["tp"] + q["fp"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--replay",
        action="store_true",
        help="Re-read both original crawls from the pinned local archive.",
    )
    group.add_argument(
        "--daily", action="store_true", help="Replay the pinned local daily extract."
    )
    args = parser.parse_args()
    raw = OUT.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    x = json.loads(raw)
    validate(x)
    if args.replay:
        need(replay() == x)
    if args.daily:
        with gzip.open(source.CACHE, "rb") as f:
            need(measure(f) == x)
    for run, panel_row in x["panels"].items():
        p = panel_row["policies"][POLICIES[0]]
        print(
            source.WINDOWS[int(run)][0],
            panel_row["calendar"]["complete"],
            "complete",
            p["counts"],
        )


if __name__ == "__main__":
    main()
