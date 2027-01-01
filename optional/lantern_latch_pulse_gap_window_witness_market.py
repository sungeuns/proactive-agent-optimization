"""Measure sparse evidence of a fresh crossing against published price ledgers."""

import argparse
import hashlib
import json
from bisect import bisect_right
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from itertools import pairwise
from multiprocessing import get_context

from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_window_matched as fuel
from . import lantern_latch_pulse_gap_window_pair_market as spot

STEM = "lantern-latch-pulse-gap-window-witness-market"
PLAN = spot.PLAN.with_name(STEM + "-plan.ko.md")
FILE = spot.FILE.with_name(STEM + ".json")
PLAN_SHA = "396faf3e1caad85c4de4548dd4458cfe82a941b2eaa2143d6e4e76310bac7d52"
PIN = "cbdc9b1d762e69488ffe7da6763812baba8e0c5c6103f741489312424a98f134"
YEARS = ("2024", "2025")
PERIODS = {"spot": spot.MONTHS, **dict.fromkeys(fuel.FUELS, YEARS)}
HOUR, WEEK, FRESH, HOLD_MS = 3600, 604800, 10800, 4630
# (gap in hours, phase in hours). Keep the two daily phases separate.
CLOCKS = {"24h": (24, 0), "24h_noon": (24, 12), "6h": (6, 0)}
RULES = ("any", "imputed", "fresh")
COUNTS = (
    "gaps",
    "low",
    "entries",
    "expired",
    "returned",
    "target",
    "hidden",
    "stable",
    "unknown",
    "moved",
)
FIELDS = (
    "hits",
    "missed",
    "late",
    "hidden_hits",
    "hidden_missed",
    "hidden_late",
    "stable_hits",
)


def samples(gap):
    """Snapshot offsets from p, excluding q, which all arms read."""
    return {
        "edges": (0,),
        "boundary": (0, gap - FRESH),
        "midpoint": (0, gap - FRESH // 2),
        "hourly": range(0, gap, HOUR),
        "half_past": (0, *range(HOUR // 2, gap, HOUR)),
        "quarter": range(0, gap, HOUR // 4),
    }


GRIDS = {h: samples(h * HOUR) for h, _ in CLOCKS.values()}
ARMS = (*GRIDS[24], "ledger")


def blank():
    return dict.fromkeys(COUNTS, 0) | {
        "arms": {
            arm: {rule: dict.fromkeys(FIELDS, 0) for rule in RULES} for arm in ARMS
        }
    }


def evidence(times, prices, cap, p, q, offsets):
    """Called for q in cap. Infer using only p, q and the indicated samples."""
    first_low = q
    b = q - FRESH
    for offset in reversed(offsets):
        t = p + offset
        if prices[bisect_right(times, t) - 1] > cap:
            return True, first_low > b, t >= b
        first_low = t
    return False, False, False


def stability(times, prices, i, q, end):
    if (end - q) * 1000 < HOLD_MS:
        return "unknown"
    for j in range(i + 1, len(times)):
        if (times[j] - q) * 1000 > HOLD_MS:
            break
        if prices[j] != prices[i]:
            return "moved"
    return "stable"


def score(row, times, prices, cap, p, q, end):
    """The ledger counts every crossing, even those gone before q."""
    first = bisect_right(times, p) - 1
    last = bisect_right(times, q) - 1
    require(first >= 0)
    entries = 0
    at = None
    for j in range(first + 1, last + 1):
        if prices[j - 1] > cap >= prices[j]:
            entries += 1
            at = times[j]
    row["gaps"] += 1
    row["entries"] += entries
    row["expired"] += entries
    if prices[last] > cap:
        return
    row["low"] += 1
    if at is None:
        # No price above the cap anywhere, so no sample can be a witness.
        require(prices[first] <= cap)
        return
    row["expired"] -= 1
    row["returned"] += 1
    target = at > q - FRESH
    hidden = prices[first] <= cap
    stable = False
    if target:
        row["target"] += 1
        row["hidden"] += hidden
        state = stability(times, prices, last, q, end)
        row[state] += 1
        stable = state == "stable"

    # Reconstruct the boundary from the last known price and feed every
    # subsequent edit to the same inference code, independently of "at".
    ledger = {0, q - FRESH - p}
    ledger.update(t - p for t in times[first + 1 : last + 1] if t < q)
    grids = GRIDS[(q - p) // HOUR] | {"ledger": sorted(ledger)}
    for name, grid in grids.items():
        found, imputed, fresh = evidence(times, prices, cap, p, q, grid)
        require(fresh <= imputed <= found and (not fresh or target))
        if name == "ledger":
            require(found and imputed == fresh == target)
        for key, yes in zip(RULES, (found, imputed, fresh), strict=True):
            count(row["arms"][name][key], yes, target, hidden, stable)


def count(side, yes, target, hidden, stable):
    if target:
        key = "hits" if yes else "missed"
        side[key] += 1
        side["hidden_" + key] += hidden
        side["stable_hits"] += yes and stable
    elif yes:
        side["late"] += 1
        side["hidden_late"] += hidden


def panel(key):
    market, period = key
    if market == "spot":
        series = spot.archive(period, Counter())
        weeks, start = range(4), 0
    else:
        series = fuel.series(market, period)
        weeks, start = range(4, 24), fuel.field.base.START
    rows = {name: blank() for name in CLOCKS}
    items = 0
    for times, prices in series:
        items += 1
        require(
            len(times) == len(prices)
            and times[0] <= start
            and all(a < b for a, b in pairwise(times))
            and min(prices) > 0
        )
        for w in weeks:
            opening = start + w * WEEK
            end = opening + WEEK
            cap = prices[bisect_right(times, opening) - 1] * 99 // 100
            for name, (hours, phase) in CLOCKS.items():
                gap = hours * HOUR
                for q in range(opening + phase * HOUR + gap, end + 1, gap):
                    score(rows[name], times, prices, cap, q - gap, q, end)
    return {"items": items, "clocks": rows}


def totals(doc, market, clock="24h"):
    out = blank()
    for panel in doc["panels"][market].values():
        row = panel["clocks"][clock]
        for field in COUNTS:
            out[field] += row[field]
        for name, rules in row["arms"].items():
            for rule, side in rules.items():
                for field, n in side.items():
                    out["arms"][name][rule][field] += n
    return out


def metadata():
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == PLAN_SHA)
    return {
        "plan": PLAN_SHA,
        "credit": {
            "spot": spot.CREDIT
            | {
                "archives": spot.SOURCE,
                "changes": "Selected Linux/UNIX zone prices over four weeks per month. Synthetic weekly caps and sparse observations.",
            },
            "fuel": fuel.CREDIT
            | {
                "archives": {y: fuel.CREDIT["archives"][y] for y in YEARS},
                "changes": "Selected diesel and SP95 price reports over 20 weeks. Synthetic weekly caps and sparse observations.",
            },
        },
    }


def nonnegative(row, fields):
    require(all(type(row[k]) is int and row[k] >= 0 for k in fields))


def validate(row):
    require(set(row) == {*COUNTS, "arms"} and set(row["arms"]) == set(ARMS))
    nonnegative(row, COUNTS)
    require(row["entries"] == row["returned"] + row["expired"])
    require(
        row["gaps"] >= row["low"] >= row["returned"] >= row["target"] >= row["hidden"]
    )
    require(row["target"] == row["stable"] + row["moved"] + row["unknown"])
    arms = row["arms"]
    for rules in arms.values():
        require(set(rules) == set(RULES))
        for side in rules.values():
            require(set(side) == set(FIELDS))
            nonnegative(side, FIELDS)
            require(side["hits"] + side["missed"] == row["target"])
            require(side["hidden_hits"] + side["hidden_missed"] == row["hidden"])
            require(
                side["hidden_hits"] <= side["hits"]
                and side["hidden_missed"] <= side["missed"]
            )
            require(
                side["hidden_late"] <= side["late"] <= row["returned"] - row["target"]
            )
            require(0 <= row["stable"] - side["stable_hits"] <= side["missed"])
            require(side["stable_hits"] <= side["hits"])
        require(rules["fresh"]["late"] == 0)
        for key in ("hits", "late", "hidden_hits", "hidden_late", "stable_hits"):
            require(rules["fresh"][key] <= rules["imputed"][key] <= rules["any"][key])
    for name in ("boundary", "hourly", "quarter", "ledger"):
        require(arms[name]["imputed"] == arms[name]["fresh"])
    for key in ("hits", "hidden_hits", "stable_hits"):
        a = [arms[k]["fresh"][key] for k in ("boundary", "hourly", "quarter", "ledger")]
        require(a == sorted(a))
    require(arms["edges"]["fresh"]["hits"] == arms["edges"]["any"]["hidden_hits"] == 0)
    require(
        arms["ledger"]["any"]["hits"] + arms["ledger"]["any"]["late"] == row["returned"]
    )
    require(arms["ledger"]["fresh"]["missed"] == 0)


def check(doc):
    info = metadata()
    require(set(doc) == {*info, "panels"} and all(doc[k] == v for k, v in info.items()))
    require(set(doc["panels"]) == set(PERIODS))
    for market, periods in PERIODS.items():
        panels = doc["panels"][market]
        require(set(panels) == set(periods))
        for data in panels.values():
            require(
                set(data) == {"items", "clocks"} and set(data["clocks"]) == set(CLOCKS)
            )
            n = data["items"]
            require(type(n) is int and n > 0)
            for name, (hours, phase) in CLOCKS.items():
                row = data["clocks"][name]
                validate(row)
                require(
                    row["gaps"]
                    == n * (4 if market == "spot" else 20) * ((168 - phase) // hours)
                )
                if phase:
                    require(row["unknown"] == 0)
            require(data["clocks"]["24h"]["entries"] == data["clocks"]["6h"]["entries"])
    return doc


def measure():
    doc = metadata() | {"panels": {m: {} for m in PERIODS}}
    keys = [(m, p) for m, periods in PERIODS.items() for p in periods]
    with ProcessPoolExecutor(2, mp_context=get_context("spawn")) as pool:
        for (market, period), row in zip(keys, pool.map(panel, keys), strict=True):
            doc["panels"][market][period] = row
    return check(doc)


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    require(raw == fuel.base.canonical(doc) and hashlib.sha256(raw).hexdigest() == PIN)
    return check(doc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--measure", action="store_true")
    mode.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.measure:
        require(not FILE.exists())
        data = measure()
        with FILE.open("xb") as stream:
            stream.write(fuel.base.canonical(data))
        print(hashlib.sha256(FILE.read_bytes()).hexdigest())
    else:
        data = read()
        if args.replay:
            require(data == measure())
    print(
        "market clock target hidden boundary_hits hourly_hits quarter_hits edge_late half_past_late"
    )
    for market in PERIODS:
        for clock in CLOCKS:
            row = totals(data, market, clock)
            arms = row["arms"]
            print(
                market,
                clock,
                row["target"],
                row["hidden"],
                *(
                    arms[name]["fresh"]["hits"]
                    for name in ("boundary", "hourly", "quarter")
                ),
                arms["edges"]["imputed"]["late"],
                arms["half_past"]["imputed"]["late"],
            )
