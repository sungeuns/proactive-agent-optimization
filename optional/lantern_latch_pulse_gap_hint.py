"""Count item-level history probes needed for a perfect answer on observed quotes."""

import argparse
import hashlib
import json
from bisect import bisect_right
from itertools import pairwise

from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_field as field
from . import station_history as source

STEM = "lantern-latch-pulse-gap-hint"
PLAN = source.ROOT / "research" / (STEM + "-plan.ko.md")
FILE = source.ROOT / "results/measured" / (STEM + ".json")
PLAN_SHA = "771cd6075949f38fc57025a6d5db23f4f49488c379e2f3fe101782c682c1b64c"
PIN = "d66cc0e5cf169edc18bb1c9ec9758095e3386e1a784c002a67a28661b9d4ff42"
YEARS = field.PANELS | {"2025": source.DIGEST}
CREDIT = field.CREDIT | {
    "archives": field.CREDIT["archives"]
    | {
        "2025": {
            "url": "https://donnees.roulez-eco.fr/opendata/annee/2025",
            "sha256": source.DIGEST,
        }
    },
    "changes": "French diesel histories, hypothetical private caps and weekly visits. Simulated item-level history requests, no actual notifications.",
}
BITS = {"none": 0, "change": 1, "rise": 1, "peak": 1, "nibble": 4, "byte": 8}
KINDS = (*BITS, "exact", "sparse")
OFFSETS = (5, 20, 50)
COUNTS = ("visits", "sent", "positive", "found", "direct", "returns")


def decide(kind, x, y, m, cap, signal):
    """Decide from public observations and a private cap. None requires a probe."""
    if y > cap:
        return False
    if x > cap:
        return True
    if not m:
        return False
    if kind == "none":
        return None
    if kind in ("change", "rise"):
        if not signal:
            return False
        # Prices are positive. A rise with one hidden price and final 1
        # must have occurred on the first edge.
        if cap == 1 or (kind == "rise" and m == 1 and y == 1 and x == cap):
            return True
        return None
    if max(x, y) + signal > cap:
        return True
    if kind in ("exact", "sparse"):
        return False
    return None if signal == (1 << BITS[kind]) - 1 else False


def blank():
    return dict.fromkeys(COUNTS, 0) | {
        "arms": {name: {"probes": 0, "bits": 0} for name in KINDS}
    }


def evidence(values):
    """All extra signals are independent of the user's threshold."""
    delta = max(values) - max(values[0], values[-1])
    return {
        "none": 0,
        "change": int(any(x != y for x, y in pairwise(values))),
        "rise": int(any(x < y for x, y in pairwise(values))),
        "peak": min(1, delta),
        "nibble": min(15, delta),
        "byte": min(255, delta),
        "exact": delta,
        "sparse": delta,
    }


def weekly(rows, times, prices):
    start = field.base.START
    left = bisect_right(times, start) - 1
    require(left >= 0 and min(prices) > 0 and prices[0] > max(OFFSETS))
    for at in range(start + source.WEEK, field.base.END + 1, source.WEEK):
        right = bisect_right(times, at, left) - 1
        values = prices[left : right + 1]
        x, y = values[0], values[-1]
        m = max(0, right - left - 1)
        hints = evidence(values)
        excess = hints["exact"]
        size = 8 * max(1, (excess.bit_length() + 6) // 7)
        bits = BITS | {"exact": size, "sparse": 1 + size * bool(excess)}
        for offset in OFFSETS:
            cap = prices[0] - offset
            row = rows[str(offset)]
            actual = y <= cap and any(price > cap for price in values[:-1])
            row["visits"] += 1
            row["sent"] += m > 0
            row["positive"] += excess > 0
            row["found"] += actual
            row["direct"] += y <= cap < x
            row["returns"] += actual and x <= cap
            for kind, arm in row["arms"].items():
                signal = hints[kind] if m else 0
                answer = decide(kind, x, y, m, cap, signal)
                arm["bits"] += bits[kind] if m else 0
                if answer is None:
                    arm["probes"] += 1
                    answer = max(x, y) + excess > cap
                require(answer is actual)
        left = right


def totals(doc, offset=20, years=tuple(field.PANELS)):
    total = blank()
    for year in years:
        item = doc["panels"][year]["rows"][str(offset)]
        for key in COUNTS:
            total[key] += item[key]
        for name, arm in total["arms"].items():
            for key in ("bits", "probes"):
                arm[key] += item["arms"][name][key]
    for arm in total["arms"].values():
        arm["bytes64"] = (arm["bits"] + 7) // 8 + 64 * arm["probes"]
    return total


def check(doc):
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == doc["plan"] == PLAN_SHA)
    require(doc["credit"] == CREDIT and doc["panels"].keys() == YEARS.keys())
    prior = field.read()
    for year, panel in doc["panels"].items():
        field.base.counts(panel["support"], field.SUPPORT)
        if year in field.PANELS:
            reference = prior["panels"][year]
            require(reference["support"] == panel["support"])
            weekly_ref = reference["days"]["7"]
            row = panel["rows"]["20"]
            require(row["found"] == weekly_ref["reachable"])
            require(row["direct"] == weekly_ref["arms"]["latest"]["found"])
            require(row["sent"] == weekly_ref["arms"]["maximum"]["extra_rows"])
        require(set(panel["rows"]) == set(map(str, OFFSETS)))
        for row in panel["rows"].values():
            require(row["visits"] == panel["support"]["selected"] * 24)
            require(row["found"] == row["returns"] + row["direct"])
            require(row["visits"] >= row["sent"] >= row["positive"] >= row["returns"])
            arms = row["arms"]
            require(set(arms) == set(KINDS))
            for name, arm in arms.items():
                field.base.counts(arm, ("probes", "bits"))
                if name in BITS:
                    require(arm["bits"] == BITS[name] * row["sent"])
                else:
                    require(arm["probes"] == 0)
            seq = [arms[n]["probes"] for n in KINDS]
            require(
                row["sent"] >= seq[0] >= seq[1] >= seq[2] >= seq[3] >= seq[4] >= seq[5]
            )


def measure():
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == PLAN_SHA)
    panels = {}
    for year, expected in YEARS.items():
        support = dict.fromkeys(field.SUPPORT, 0)
        rows = {str(k): blank() for k in OFFSETS}
        for times, prices in field.histories(year, expected, support):
            weekly(rows, times, prices)
        panels[year] = {"support": support, "rows": rows}
    doc = {"credit": CREDIT, "plan": PLAN_SHA, "panels": panels}
    check(doc)
    return doc


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    require(hashlib.sha256(raw).hexdigest() == PIN and field.base.canonical(doc) == raw)
    check(doc)
    return doc


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--measure", action="store_true")
    group.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.measure:
        data = field.base.canonical(measure())
        require(FILE.resolve() == FILE)
        with FILE.open("xb") as out:
            out.write(data)
        print(hashlib.sha256(data).hexdigest())
    else:
        original = read()
        if args.replay:
            require(original == measure())
        print("Verified three years of weekly history requests.")
