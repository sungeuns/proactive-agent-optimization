"""Can an end date already printed with a lower promotion help ration follow-ups?
Offline analysis of pinned PromoFull snapshots. No checkout or notification traffic.
"""

import argparse
import hashlib
import json
import random
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal
from typing import NamedTuple
from xml.etree import ElementTree

from tools.sale_times import require, unique

from . import nativehistory as n

h = n.h
OUT = h.OUT.with_name("windowcap-source.json")
MANIFEST = "9a6a0a4f52e79ba3cb35b02df883d611bc1cef68ae2f7d2ce67197ba54bb54d6"
SHA = "3e2bd8419f9afa84fc7a4696f14f7c11bb4e92a3d8f8ecfacb618c3066430016"
BUDGETS = (1, 5, 12, 24)
SEEDS = 64
FIRST = (11, 18)
LAST = 25


class Capture(n.Capture):
    def clear(self):
        super().clear()
        self.hours = {}

    def add(self, row):
        super().add(row)
        k = row["chainid"], row["storeid"], row["promotionid"]
        self.hours[k] = row["promotionendhour"].split(".")[0]


class View(NamedTuple):
    branches: set
    active: dict
    listed: dict
    ends: dict


def view(stamp, offers, units):
    listed = defaultdict(set)
    active = defaultdict(set)
    ends = defaultdict(set)
    for key, offer in offers.items():
        if offer.start > stamp:
            continue
        for sku, amount in units[key].items():
            product = (key[:2], sku)
            # Negative control: also look at the printed amounts without an end-date filter.
            listed[product].add(amount)
            if stamp < offer.end:
                active[product].add(amount)
                ends[product].add((offer.end, units.hours[key]))
    return View({k[:2] for k in offers}, dict(active), dict(listed), dict(ends))


def load(folder, seller):
    raw = h.OUT.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == MANIFEST)
    pins = h.verify(json.loads(raw))["sellers"][seller]["files"]
    data = {}
    for version in h.VERSIONS:
        name = f"{seller}-{version}.csv"
        units = Capture()
        stamp, offers, audit = h.read(folder / name, units)
        require(audit["sha256"] == pins[name]["sha256"])
        data[stamp] = view(stamp, offers, units)
    require(sorted(data) == list(data))
    return data


def public(rows):
    """Only anonymous numeric slots, original amounts and end dates enter either table."""
    rows = sorted(rows)
    html = (
        "<table><tr><th>slot</th><th>amount</th><th>end</th></tr>"
        + "".join(
            f"<tr><td>{i}</td><td>{p}</td><td>{end}</td></tr>" for i, p, end in rows
        )
        + "</table>"
    ).encode()
    packed = json.dumps(rows, separators=(",", ":")).encode()
    left = [
        (int(k.text), p.text, e.text) for k, p, e in ElementTree.fromstring(html)[1:]
    ]
    right = [tuple(row) for row in json.loads(packed)]
    require(rows == left == right)
    return left, {"html": len(html), "json": len(packed), "rows": len(rows)}


def state(amounts, base, low):
    if not amounts:
        return "A"
    if len(amounts) > 1:
        return "X"
    value = min(amounts)
    if value < base:
        return "L" if value == low else "D"
    return "R" if value == base else "H"


def cohort(data, first, salt):
    start = date(2026, 12, first)
    initial = data[start]
    keys = sorted(k for k, v in initial.active.items() if len(v) == 1)
    random.Random(salt).shuffle(keys)
    aliases = {k: i for i, k in enumerate(keys, 1)}
    base = {k: min(initial.active[k]) for k in keys}
    trace = {}
    low = {}
    sizes = Counter()
    for d in range(first + 1, LAST + 1):
        day = date(2026, 12, d)
        snapshot = data.get(day)
        live = {}
        if snapshot:
            rows = []
            for k, values in snapshot.active.items():
                if k not in base or len(values) != 1:
                    continue
                ends = {end for end, _ in snapshot.ends[k]}
                end = str(min(ends)) if len(ends) == 1 else "?"
                rows.append((aliases[k], str(min(values)), end))
            decoded, cost = public(rows)
            sizes.update(cost)
            for slot, value, end in decoded:
                k = keys[slot - 1]
                amount = Decimal(value)
                live[k] = 0 if end == "?" else (date.fromisoformat(end) - day).days
                if amount < base[k] and k not in low:
                    low[k] = amount
                    hours = {hour for _, hour in snapshot.ends[k]}
                    trace[k] = {
                        "slot": slot,
                        "day": d,
                        "hour": next(iter(hours)) if len(hours) == 1 else "mixed",
                        "active": "",
                        "listed": "",
                        "left": [],
                    }
        for k, row in trace.items():
            if not snapshot or k[0] not in snapshot.branches:
                a = b = "G" if not snapshot else "B"
                left = 0
            else:
                a = state(snapshot.active.get(k), base[k], low[k])
                b = state(snapshot.listed.get(k), base[k], low[k])
                left = live[k] if a in "LD" else 0
            row["active"] += a
            row["listed"] += b
            row["left"].append(left)
    return {
        "registered": len(keys),
        "projection": dict(sizes),
        "rows": sorted(trace.values(), key=lambda r: r["slot"]),
    }


def measure(folder):
    blocks = {}
    for i, seller in enumerate(h.SELLERS):
        data = load(folder, seller)
        blocks[seller] = {
            "dates": [str(d) for d in data],
            "cohorts": {
                str(first): cohort(data, first, 88000 + 100 * i + first)
                for first in FIRST
            },
        }
    return {"manifest": MANIFEST, "sellers": blocks}


def next_day(row, field="active"):
    return row[field][1:2] or "C"


def signals(rows, field="active"):
    counts = Counter(dict.fromkeys(("tp", "fp", "tn", "fn", "unknown"), 0))
    next_states = Counter()
    for row in rows:
        state_ = next_day(row, field)
        next_states[state_] += 1
        left = row["left"][0]
        if not left or state_ not in "LDARH":
            counts["unknown"] += 1
            continue
        stop = state_ in "ARH"
        urgent = left == 1
        counts[("t" if stop == urgent else "f") + ("p" if urgent else "n")] += 1
    return {"day_after": dict(next_states), "predict_next_day": dict(counts)}


def summarize(rows):
    drift = Counter()
    returns = Counter()
    histogram = Counter()
    for row in rows:
        track = row["active"]
        loss = next((j for j, s in enumerate(track) if s not in "LD"), None)
        if loss is None:
            drift["last_day_only" if len(track) == 1 else "low_through_last"] += 1
        else:
            event = track[loss]
            drift[event] += 1
            histogram[str(loss)] += 1
            if "L" in track[loss + 1 :] or "D" in track[loss + 1 :]:
                returns[event] += 1
    return {
        "matches": len(rows),
        "first_date": dict(Counter(str(r["day"]) for r in rows)),
        "lead_days": dict(Counter(str(r["left"][0]) for r in rows)),
        "hour": dict(Counter(r["hour"] for r in rows)),
        "active": signals(rows),
        "without_end_filter": signals(rows, "listed"),
        "any_day_diff_without_end_filter": sum(
            r["active"] != r["listed"] for r in rows
        ),
        "first_break": dict(drift),
        "returns_after_break": dict(returns),
        "days_to_first_break": dict(histogram),
        "final": dict(Counter(r["active"][-1] for r in rows)),
    }


def order(rows, seed):
    # Independent priority for each anonymous registration. The date, amount and
    # event outcome do not enter this ranking. Unmatched slots never need a query.
    return sorted(
        rows, key=lambda k: hashlib.sha256(f"{seed}:{k[0]}:{k[1]}".encode()).digest()
    )


def queue(rows, ranking, limit, deadline, last=LAST):
    # Selected visits consume one unit and retire that watch. No confirmation is claimed.
    selected = {}
    cursor = 0
    for day in range(1, last + 1):
        pending = []
        for index, key in enumerate(ranking):
            r = rows[key]
            if key in selected or day < r["day"]:
                continue
            i = day - r["day"]
            if r["active"][i] in "LD":
                left = r["left"][i]
                pending.append(
                    (
                        (left or 10**6) if deadline else 0,
                        (index - cursor) % len(ranking),
                        index,
                        key,
                    )
                )
        for _, _, index, key in sorted(pending)[:limit]:
            cursor = (index + 1) % len(ranking)
            selected[key] = day
    return selected


def score(rows, picks):
    same = [key for key, day in picks.items() if day == rows[key]["day"]]
    return {
        "visits": len(picks),
        "same_day": len(same),
        "before_rebound_or_absence": sum(next_day(rows[k]) in "ARH" for k in same),
        "before_conflict": sum(next_day(rows[k]) == "X" for k in same),
        "lag_days": sum(d - rows[k]["day"] for k, d in picks.items()),
    }


def budget(rows):
    output = {}
    orders = [order(rows, seed) for seed in range(SEEDS)]
    for limit in BUDGETS:
        rotate = [score(rows, queue(rows, r, limit, False)) for r in orders]
        end = [score(rows, queue(rows, r, limit, True)) for r in orders]

        def aggregate(group):
            return {
                key: [min(values), sum(values), max(values)]
                for key in group[0]
                for values in [[x[key] for x in group]]
            }

        output[str(limit)] = {
            "round_robin": aggregate(rotate),
            "earliest_end": aggregate(end),
            "visits_more_equal_less": [
                sum(
                    (a["visits"] > b["visits"]) - (a["visits"] < b["visits"]) == sign
                    for a, b in zip(end, rotate, strict=True)
                )
                for sign in (1, 0, -1)
            ],
        }
    return output


def table(data):
    require(
        data["manifest"] == hashlib.sha256(h.OUT.read_bytes()).hexdigest() == MANIFEST
    )
    known = n.verify(json.loads(n.OUT.read_bytes()))["sellers"]
    require(data["sellers"].keys() == h.SELLERS.keys())
    totals = {}
    for start in FIRST:
        groups = {}
        combined = {}
        registered = 0
        for seller, s in data["sellers"].items():
            require(s["dates"] == known[seller]["dates"])
            cohort = s["cohorts"][str(start)]
            ref = known[seller]["registered" if start == 11 else "last_week"]
            require(cohort["registered"] == ref["registered"])
            registered += cohort["registered"]
            rows = cohort["rows"]
            require(len(rows) == ref["ever_lower"])
            for row in rows:
                key = seller, row["slot"]
                require(0 < row["slot"] <= cohort["registered"] and key not in combined)
                require(start < row["day"] <= LAST and row["active"].startswith("L"))
                require(
                    len(row["left"])
                    == len(row["active"])
                    == len(row["listed"])
                    == LAST + 1 - row["day"]
                )
                require(set(row["active"] + row["listed"]) <= set("LDARHXGB"))
                require(
                    all(
                        type(v) is int and v >= 0 and (a in "LD" or v == 0)
                        for a, v in zip(row["active"], row["left"], strict=True)
                    )
                )
                combined[key] = row
            groups[seller] = summarize(rows)
        totals[str(start)] = {
            "registered": registered,
            "sellers": groups,
            "overall": summarize(list(combined.values())),
            "budget": budget(combined),
        }
    return totals


def build(folder):
    source = measure(folder)
    return {"source": source, "outcomes": table(source)}


def verify():
    raw = OUT.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == SHA)
    saved = json.loads(raw, object_pairs_hook=unique)
    require(saved["outcomes"] == table(saved["source"]))
    return saved


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    flags = parser.add_mutually_exclusive_group()
    flags.add_argument("--write", action="store_true")
    flags.add_argument("--crosscheck", action="store_true")
    args = parser.parse_args()
    if args.write:
        result = build(h.FOLDER)
        raw = (
            json.dumps(result, sort_keys=True, separators=(",", ":")) + "\n"
        ).encode()
        OUT.write_bytes(raw)
        print(hashlib.sha256(raw).hexdigest())
    else:
        result = verify()
        if args.crosscheck:
            require(build(h.FOLDER) == result)
    for start, group in result["outcomes"].items():
        print(start, group["overall"])
        for b, c in group["budget"].items():
            print(b, c)


if __name__ == "__main__":
    main()
