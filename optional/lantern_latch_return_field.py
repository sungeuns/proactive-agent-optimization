"""Can a returning watch find a still-active price episode after a gap?

Exploratory reuse of the station panel. Enrollment and episode counts had
already been inspected. Before comparing histories we selected the following
rules. Keep January separate and score April, July and November individually
and together. Hold the initial price less 20 euro cents for ten litres for a
week. Reconnect every 24 hours or 6 hours from local midnight, with Sunday's
final check at 23:59:59. Observe all intervening seller changes. Compare the
last device quote and current quote, the last pair of seller changes, their
union and a peak history. Hold every arm across an interruption or more than
33 states including the anchor. A clean current observation anchors the next
interval. Count first versus subsequent episodes and wrong starting edits.
No real device, user, delivery, checkout, transport or inventory measurement.
"""

import argparse
import hashlib
import json
from bisect import bisect_right
from collections import Counter
from functools import lru_cache
from itertools import pairwise

from tools import lantern_latch_recover as recovery

from . import station_history as source

OUT = source.ROOT / "results/measured/lantern-latch-return-field.json"
PIN = "d66705fd377573479bd6c186d249b89d715bfa2ef63ed76f9c690a7bb2d00fda"
LABELS = ("jan", "apr", "jul", "nov")
HOURS = (24, 6)
need = recovery.f.need
WINDOW = recovery.resume.WINDOW
FIELDS = [
    "weeks",
    "active_weeks",
    "visits",
    "episodes",
    "restorations",
    "elapsed",
    "held_outage",
    "held_window",
    "outage_visits",
    "window_visits",
    "clean_visits",
    "active",
    "first",
    "later",
    "one_shot",
    "fixed_anchor",
    "repeated",
    "fixed_after_hold",
    "endpoints",
    "endpoints_later",
    "last_pair",
    "last_pair_later",
    "either",
    "either_later",
    "endpoints_wrong_origin",
    "history",
    "history_later",
    "same_total_return",
]


@lru_cache(maxsize=8192)
def retained(amounts, cap):
    """Use the integer algorithm only. No exchange rate or KRW publication."""
    need(2 <= len(amounts) <= WINDOW and None not in amounts)
    base = {"series": "Panel", "item": 1, "sku": "Fuel", "seq": 1}
    board = None
    for seq, amount in enumerate(amounts, 1):
        head = base | {"seq": seq}
        board = recovery.resume.advance(
            board, head | {"totals": [["00000", "99999", amount]]}
        )
    return recovery.candidate(board, base, "00000", cap, head)


def week(w, hours, out):
    """Each 1-indexed local revision is scoped to this offline interval."""
    need(hours in HOURS and len(w.times) == len(w.totals) and w.times[0] == 0)
    need(w.totals[0] > w.ceiling > 0 and w.times[-1] < source.WEEK)
    need(all(a < b for a, b in pairwise(w.times)))
    cap = w.ceiling
    edits = w.totals
    out["weeks"] += 1
    start = seen = caught = 0
    # Track episode identity even when the chosen policy has to abstain.
    active = None
    last_fixed = None
    for visit in range(hours * 3600, source.WEEK + 1, hours * 3600):
        stop = bisect_right(w.times, min(visit, source.WEEK - 1)) - 1
        path = edits[start : stop + 1]
        start = stop
        out["visits"] += 1
        begins = []
        for i, (before, after) in enumerate(pairwise(path), 2):
            if after is None or after > cap:
                active = None
            elif before is None or before > cap:
                seen += 1
                active = seen
                begins.append(i)
                out["restorations"] += int(before is None)
        origin = begins[-1] if begins and active is not None else None
        out["episodes"] += len(begins)
        out["elapsed"] += len(begins) - int(origin is not None)
        if None in path:
            out["outage_visits"] += 1
            out["held_outage"] += int(origin is not None)
            continue
        if len(path) > WINDOW:
            out["window_visits"] += 1
            out["held_window"] += int(origin is not None)
            continue
        out["clean_visits"] += 1
        if path[-1] > cap:
            need(active is None and origin is None)
            continue
        # Restart with only the original enrollment amount and budget.
        out["fixed_anchor"] += 1
        if active == last_fixed:
            out["repeated"] += 1
        elif origin is None:
            out["fixed_after_hold"] += 1
        last_fixed = active
        if len(path) == 1:
            need(origin is None)
            continue
        known, last = path[0] > cap, path[-2] > cap
        found = retained(tuple(path), cap)
        need(found == origin)
        if found is None:
            need(not known and not last)
            continue
        later = active > 1
        out["active"] += 1
        out["later" if later else "first"] += 1
        out["one_shot"] += int(caught == 0)
        caught += 1
        out["same_total_return"] += int(path[0] == path[-1])
        out["endpoints_wrong_origin"] += int(known and origin != len(path))
        for name, hit in (
            ("endpoints", known),
            ("last_pair", last),
            ("either", known or last),
            ("history", True),
        ):
            out[name] += int(hit)
            out[name + "_later"] += int(hit and later)
    out["active_weeks"] += int(seen > 0)
    need((w.first is not None) == (seen > 0))


def check(row, hours):
    need(set(row) == set(FIELDS))
    need(all(type(n) is int and n >= 0 for n in row.values()))
    need(row["visits"] == row["weeks"] * 168 // hours)
    need(
        row["visits"]
        == sum(row[k] for k in ("clean_visits", "outage_visits", "window_visits"))
    )
    need(
        row["episodes"]
        == sum(row[k] for k in ("elapsed", "held_outage", "held_window", "active"))
    )
    need(row["active"] == row["first"] + row["later"] == row["history"])
    need(
        row["fixed_anchor"] == row["active"] + row["repeated"] + row["fixed_after_hold"]
    )
    need(row["first"] <= row["one_shot"] <= row["active_weeks"] <= row["weeks"])
    need(row["first"] == row["endpoints"] - row["endpoints_later"])
    need(row["history_later"] == row["later"])
    need(row["same_total_return"] <= row["active"] - row["endpoints"])
    need(row["endpoints_wrong_origin"] <= row["endpoints"])
    for suffix in ("", "_later"):
        a, b, c, d = [
            row[k + suffix] for k in ("endpoints", "last_pair", "either", "history")
        ]
        need(max(a, b) <= c <= min(a + b, d))


def pooled(parts):
    return {k: sum(row[k] for row in parts) for k in FIELDS}


def report():
    stats, panels = source.load()
    results = {}
    for h in HOURS:
        groups = {}
        for label, panel in zip(LABELS, panels, strict=True):
            row = Counter(dict.fromkeys(FIELDS, 0))
            for w in panel:
                week(w, h, row)
            groups[label] = dict(row)
        groups["apr_jul_nov"] = pooled([groups[k] for k in LABELS[1:]])
        results[str(h)] = groups
    return {
        "archive": source.DIGEST,
        "source": dict(stats),
        "scope": "2025 French diesel. Reconnection at fixed wall times. EUR cents for 10 L. No real alert.",
        "hours": results,
    }


def verify(data):
    need(
        data["archive"] == source.DIGEST and set(data["hours"]) == set(map(str, HOURS))
    )
    for h in HOURS:
        groups = data["hours"][str(h)]
        need(groups["apr_jul_nov"] == pooled([groups[k] for k in LABELS[1:]]))
        for row in groups.values():
            check(row, h)
    for label, day in data["hours"]["24"].items():
        short = data["hours"]["6"][label]
        for key in ("weeks", "active_weeks", "episodes", "restorations"):
            need(day[key] == short[key])
        need(day["active"] <= short["active"])


def read():
    raw = OUT.read_bytes()
    need(hashlib.sha256(raw).hexdigest() == PIN)
    data = json.loads(raw)
    verify(data)
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--replay", action="store_true", help="Re-read the optional local archive"
    )
    args = parser.parse_args()
    saved = read()
    if args.replay:
        need(report() == saved)
    print(saved["hours"]["24"]["apr_jul_nov"])
