"""Offline replay of appointment clocks and advance promotion bulletins."""

import argparse
import csv
import hashlib
import json
from bisect import bisect_left
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile

from . import activation_history as promos
from . import station_history as fuel

PLAN = fuel.ROOT / "research/agenda-history-plan.ko.md"
PIN = "622ea6803d021a25daca673fddf6658e9a3c0d356e5105bf59473b240f33a3f7"
OUT = fuel.ROOT / "results/agenda-history.json"
DAY = fuel.DAY
WEEK = fuel.WEEK
STARTS = tuple(
    (date(2025, m, d) - fuel.ORIGIN).days * DAY for m, d in ((5, 5), (8, 4), (12, 1))
)
MEASURES = (
    "used",
    "touched",
    "right",
    "wrong",
    "minute5",
    "minute15",
    "hour",
    "first_window",
)
METHODS = (
    "even",
    "market",
    "store",
    "day_pool",
    "day_store",
    "day_late",
    "any_change",
    "appointment",
    "next_only",
    "sunday",
    "hybrid",
    "early10",
    "late10",
    "early30",
    "late30",
    "retry",
    "confirm10",
    "day_price",
    "appointment_price",
    "confirm10_price",
)


def require(ok):
    if not ok:
        raise ValueError("Invalid agenda history")


def zeros(labels):
    return Counter(dict.fromkeys(labels, 0))


def cuts(times, amounts):
    """All downward revisions, including availability after interruption."""
    return [
        t
        for t, p, old in zip(times[1:], amounts[1:], amounts[:-1], strict=True)
        if p and (not old or p < old)
    ]


def stations():
    require(hashlib.sha256(fuel.ARCHIVE.read_bytes()).hexdigest() == fuel.DIGEST)
    data = []
    with ZipFile(fuel.ARCHIVE) as z, z.open("PrixCarburants_annuel_2025.xml") as source:
        for _, station in ElementTree.iterparse(source):
            if station.tag != "pdv":
                continue
            if station.find('./horaires[@automate-24-24="1"]') is not None:
                history = fuel.trace(station)
                if history:
                    data.append((history, cuts(*history[1:])))
            station.clear()
    require(len(data) == 5281)
    return data


def peaks(points, period, default):
    """Up to two minute ticks via greedy coverage of distinct training events."""
    hist = Counter()
    for t in points:
        for tick in range((t + 59) // 60 * 60, min(period, t + 885), 60):
            hist[tick] += 1
    if not hist:
        return default
    a = max(hist, key=lambda t: (hist[t], -t))
    for t in points:
        if t <= a < t + 885:
            for tick in range((t + 59) // 60 * 60, min(period, t + 885), 60):
                hist[tick] -= 1
    b = max(hist, key=lambda t: (hist[t], -t))
    if not hist[b]:
        b = next(t for t in default if t != a)
    return a, b


def fit(stores, monday):
    events = []
    for data, _ in stores:
        for k in range(1, 9):
            week = fuel.window(data, monday - k * WEEK)
            if week and week.first is not None:
                events.append(week.first)
    require(events)
    weekly = peaks(events, WEEK, (DAY + 43200, 4 * DAY + 43200))
    daily = peaks([x % DAY for x in events], DAY, (43200, 64800))
    pooled = [
        peaks([t % DAY for t in events if t // DAY == k], DAY, daily) for k in range(7)
    ]
    busy = Counter(t // DAY for t in events)
    days = sorted(range(7), key=lambda k: (-busy[k], k))[:2]
    return weekly, daily, pooled, days


def choose(week, history, monday, model):
    weekly, daily, pooled, days = model
    prior = history[
        bisect_left(history, monday - 8 * WEEK) : bisect_left(history, monday)
    ]
    routine = peaks([t % DAY for t in prior], DAY, daily)
    declines = cuts(week.times, week.totals)
    dates = sorted({t // DAY for t in declines})
    conditionals = [] if week.first is None else [week.first]
    known = [] if not conditionals else [conditionals[0] // DAY]

    def timed(times, offset):
        return [t + offset for t in times]

    # Only one future time per read, as in a product page returning the next appointment.
    sequential = timed(declines[:1], 60)
    if sequential:
        sequential.extend(timed([t for t in declines if t > sequential[0]][:1], 60))

    def on_days(ds, kind):
        if not ds:
            return []

        def slot(k, index):
            choices = pooled[k] if kind == "pool" else routine
            return k * DAY + (DAY - 60 if kind == "late" else choices[index])

        out = [slot(k, 0) for k in ds[:2]]
        if len(out) == 1 and kind != "late":
            out.append(slot(ds[0], 1))
        return out

    return (
        {
            "market": weekly,
            "store": [d * DAY + routine[0] for d in days],
            "day_pool": on_days(dates, "pool"),
            "day_store": on_days(dates, "store"),
            "day_late": on_days(dates, "late"),
            "any_change": timed(week.times[1:], 60),
            "appointment": timed(declines, 60),
            "next_only": sequential,
            "sunday": [WEEK - 60, 4 * DAY + 43200],
            "hybrid": [*sequential[:1], WEEK - 60],
            "early10": timed(declines, -540),
            "late10": timed(declines, 660),
            "early30": timed(declines, -1740),
            "late30": timed(declines, 1860),
            "retry": timed(declines[:1], -540) + timed(declines[:1], 300),
            "confirm10": timed(declines, 600),
            "day_price": on_days(known, "store"),
            "appointment_price": timed(conditionals, 60),
            "confirm10_price": timed(conditionals, 600),
        },
        len(declines),
        len(prior),
    )


def outcome(week, proposal, budget, until):
    used = 0
    for tick in sorted(set(proposal[:budget])):
        if tick <= 0 or tick + 15 >= WEEK:
            continue
        used += 1
        amount = week.current(tick)
        if amount and amount <= week.ceiling:
            at = tick + 15
            if week.current(at) != amount:
                return (used, 1, 0, 1, 0, 0, 0, 0)
            delta = at - week.first
            return (
                used,
                1,
                1,
                0,
                int(delta < 300),
                int(delta < 900),
                int(delta < 3600),
                int(at < until),
            )
    return (used, int(used > 0), 0, 0, 0, 0, 0, 0)


def score_week(week, proposals, n, until):
    return {
        name: outcome(
            week,
            (WEEK // 2,)
            if name == "even" and n == 1
            else (WEEK // 4, 3 * WEEK // 4)
            if name == "even"
            else proposals[name],
            n,
            until,
        )
        for name in METHODS
    }


def replay():
    stores = stations()
    panels = {}
    for first in STARTS:
        counts = zeros(
            (
                "watches",
                "opportunities",
                "all_changes",
                "declines",
                "no_local_history",
                "under15",
                "under60",
            )
        )
        records = {n: {m: zeros(MEASURES) for m in METHODS} for n in (1, 2)}
        clocks = []
        for j in range(4):
            monday = first + j * WEEK
            fit_result = fit(stores, monday)
            clocks.append(list(fit_result[0]))
            for data, history in stores:
                w = fuel.window(data, monday)
                if w is None:
                    continue
                p, declines, prior = choose(w, history, monday, fit_result)
                counts["watches"] += 1
                counts["all_changes"] += len(w.times) - 1
                counts["declines"] += declines
                counts["no_local_history"] += int(not prior)
                end = WEEK
                if w.first is not None:
                    counts["opportunities"] += 1
                    end = next(
                        (
                            t
                            for t, v in zip(w.times, w.totals, strict=True)
                            if t > w.first and (not v or v > w.ceiling)
                        ),
                        WEEK,
                    )
                    counts["under15"] += int(end - w.first < 900)
                    counts["under60"] += int(end - w.first < 3600)
                for n, bucket in records.items():
                    for arm, entry in score_week(w, p, n, end).items():
                        r = bucket[arm]
                        for key, value in zip(MEASURES, entry, strict=True):
                            r[key] += value
        panels[str(fuel.ORIGIN.fromordinal(fuel.ORIGIN.toordinal() + first // DAY))] = {
            "counts": counts,
            "weekly_ticks_s": clocks,
            "budgets": {str(n): s for n, s in records.items()},
        }
    return panels


BULLETINS = tuple(f"citymarketshops-{i}.csv" for i in (681, 682, 689))
OCT5 = date(2026, 10, 5)
STATUSES = (
    "blocked",
    "unobserved",
    "item_missing",
    "earlier",
    "later",
    "ended",
    "higher",
    "lower",
    "same_other_terms",
    "identical",
)
MATCHES = ("identical", "same_other_terms")


def unit_prices(row):
    items = json.loads(row["promotionitems"])
    nested = "promotionitem" in items
    lines = items.get("promotionitem" if nested else "item", [])
    indexes = defaultdict(set)
    for line in lines if isinstance(lines, list) else [lines]:
        source = line if nested else row
        code = line.get("itemcode", "")
        if not code.isdecimal():
            continue
        try:
            qty = Decimal(source.get("minqty", ""))
            amount = Decimal(source.get("discountedprice", "")) * 100
            valid = qty == 1 and amount.is_finite() and 0 < amount == int(amount)
        except InvalidOperation:
            valid = False
        indexes[code].add(
            (int(amount), "item" if nested else "promotion") if valid else None
        )
    return {
        code: next(iter(values))
        for code, values in indexes.items()
        if len(values) == 1 and None not in values
    }


def bulletin(path):
    dates, _ = promos.read(path)
    snap = dates[max(dates)]
    prices = {}
    previous = csv.field_size_limit(32000000)
    try:
        with path.open(encoding="utf8", newline="") as source:
            for row in promos.c.restore(csv.DictReader(source)):
                match = promos.h.PATTERN.fullmatch(row["file_name"])
                k = row["chainid"], row["storeid"], row["promotionid"]
                if (
                    date.fromisoformat(match[3]) != snap.day
                    or k[:2] != match.group(1, 2)
                    or k in snap.blocked
                    or k not in snap.offers
                ):
                    continue
                for code, p in unit_prices(row).items():
                    prices[k, code] = p
    finally:
        csv.field_size_limit(previous)
    return snap, prices


def status(key, previous, current):
    k, _ = key
    old, prices = previous
    later, new = current
    a = old.offers[k]
    if k in later.blocked:
        return "blocked"
    if k not in later.offers:
        return "unobserved"
    if key not in new:
        return "item_missing"
    b = later.offers[k]
    if a.start != b.start:
        return "earlier" if b.start < a.start else "later"
    if later.day >= b.end:
        return "ended"
    if new[key][0] != prices[key][0]:
        return "higher" if new[key][0] > prices[key][0] else "lower"
    return "identical" if a == b else "same_other_terms"


def compare(first, second, last):
    before, p = first
    mid, _ = second
    after, r = last
    due = [key for key in p if before.day < before.offers[key[0]].start <= after.day]
    active = [
        key
        for key in r
        if mid.day < after.offers[key[0]].start <= after.day < after.offers[key[0]].end
    ]
    alternate = defaultdict(set)
    for k, sku in r:
        a = after.offers[k]
        if a.start <= after.day < a.end:
            alternate[k[:2], sku, a.start, r[k, sku][0]].add(k)
    stats = {}
    for name, keys in (
        ("all", due),
        ("item_only", [key for key in due if p[key][1] == "item"]),
        ("oct5", [key for key in due if before.offers[key[0]].start == OCT5]),
    ):
        later = zeros(STATUSES)
        earlier = zeros(STATUSES)
        summary = zeros(("retained_both", "lost_by_filter", "same_value_other_id"))
        for key in keys:
            k, sku = key
            a = status(key, first, second)
            b = status(key, first, last)
            earlier[a] += 1
            later[b] += 1
            if b in MATCHES:
                summary["retained_both" if a in MATCHES else "lost_by_filter"] += 1
            elif alternate[k[:2], sku, before.offers[k].start, p[key][0]] - {k}:
                summary["same_value_other_id"] += 1
        stats[name] = {
            "items": len(keys),
            "campaigns": len({k for k, _ in keys}),
            "branch_skus": len({(k[:2], sku) for k, sku in keys}),
            "amount_source": Counter(p[x][1] for x in keys),
            "starts": Counter(str(before.offers[k].start) for k, _ in keys),
            "oct4": earlier,
            "oct10": later,
            "matching": summary,
        }
    stats["reverse"] = {
        "items": len(active),
        "campaigns": len({k for k, _ in active}),
        "branch_skus": len({(k[:2], sku) for k, sku in active}),
        "amount_source": Counter(r[x][1] for x in active),
        "largest_campaign": max(Counter(k for k, _ in active).values(), default=0),
        "starts": Counter(str(after.offers[k].start) for k, _ in active),
    }
    for name, b in (("oct3", first), ("oct4", second)):
        stats["reverse"][name] = sum(
            x in b[1] and status(x, b, last) in MATCHES for x in active
        )
        stats["reverse"][name + "_nested"] = sum(
            x in b[1] and b[1][x][1] == "item" and status(x, b, last) in MATCHES
            for x in active
            if r[x][1] == "item"
        )
    return stats


def aggregate(panels):
    totals = {n: {m: zeros(MEASURES) for m in METHODS} for n in ("1", "2")}
    counts = Counter()
    for panel in panels.values():
        counts.update(panel["counts"])
        for n, methods in panel["budgets"].items():
            for name, r in methods.items():
                totals[n][name].update(r)
    return {"counts": counts, "budgets": totals}


def threshold(base, good):
    if good <= base or good < 10 * base:
        return None
    return round(9 * base / (good - base), 6)


def boundaries(summary):
    out = {}
    for n, records in summary["budgets"].items():
        rows = {}
        for metric in ("minute5", "minute15", "hour", "right"):
            a = records["appointment"][metric]
            e = records["early10"][metric]
            for baseline in ("market", "store", "day_store"):
                b = records[baseline][metric]
                rows[baseline + "_" + metric] = {
                    "ratio": round(a / b, 6),
                    "coverage_10x_with_fallback": threshold(b, a),
                    "accurate_share_to_match_early10_else": round((b - e) / (a - e), 6)
                    if e < b <= a
                    else None,
                }
        out[n] = rows
    return out


def build(folder):
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == PIN)
    inputs = [bulletin(folder / file) for file in BULLETINS]
    require([s.day.day for s, _ in inputs] == [3, 4, 10])
    panels = replay()
    total = aggregate(panels)
    return {
        "plan": PIN,
        "archives": {**{f: promos.SHA[f] for f in BULLETINS}, "2025.zip": fuel.DIGEST},
        "bulletins": compare(*inputs),
        "fuel": panels,
        "total": total,
        "limits": boundaries(total),
    }


def verify(result):
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == result["plan"] == PIN)
    require(
        result["archives"]
        == {**{f: promos.SHA[f] for f in BULLETINS}, "2025.zip": fuel.DIGEST}
    )
    panels = result["fuel"]
    require(set(panels) == {"2025-05-05", "2025-08-04", "2025-12-01"})
    for panel in panels.values():
        c = panel["counts"]
        require(0 <= c["under15"] <= c["under60"] <= c["opportunities"] <= c["watches"])
        require(c["opportunities"] <= c["declines"] <= c["all_changes"])
        require(len(panel["weekly_ticks_s"]) == 4)
        for pair in panel["weekly_ticks_s"]:
            require(len(set(pair)) == len(pair) == 2)
            require(all(0 <= t < WEEK and t % 60 == 0 for t in pair))
        require(set(panel["budgets"]) == {"1", "2"})
        for n, arms in panel["budgets"].items():
            require(set(arms) == set(METHODS))
            for r in arms.values():
                require(set(r) == set(MEASURES))
                require(all(type(v) is int and v >= 0 for v in r.values()))
                require(
                    r["minute5"]
                    <= r["minute15"]
                    <= r["hour"]
                    <= r["right"]
                    <= c["opportunities"]
                )
                require(r["first_window"] <= r["right"])
                require(r["right"] + r["wrong"] <= r["touched"] <= c["watches"])
                require(r["touched"] <= r["used"] <= int(n) * r["touched"])
        require(
            panel["budgets"]["1"]["next_only"] == panel["budgets"]["1"]["appointment"]
        )
    summary = aggregate(panels)
    require(summary == result["total"] and result["limits"] == boundaries(summary))
    for cohort in ("all", "item_only", "oct5"):
        c = result["bulletins"][cohort]
        require(
            sum(c["starts"].values()) == sum(c["amount_source"].values()) == c["items"]
        )
        for t in ("oct4", "oct10"):
            require(set(c[t]) == set(STATUSES) and sum(c[t].values()) == c["items"])
            require(all(type(v) is int and v >= 0 for v in c[t].values()))
        matching = c["matching"]
        require(matching["retained_both"] <= sum(c["oct4"][k] for k in MATCHES))
        require(
            matching["same_value_other_id"] + sum(c["oct10"][k] for k in MATCHES)
            <= c["items"]
        )
        require(
            sum(c["oct10"][k] for k in MATCHES)
            == matching["retained_both"] + matching["lost_by_filter"]
        )
    all_items = result["bulletins"]["all"]
    item_only = result["bulletins"]["item_only"]
    require(all_items["amount_source"]["item"] == item_only["items"])
    require(all_items["starts"][str(OCT5)] == result["bulletins"]["oct5"]["items"])
    reverse = result["bulletins"]["reverse"]
    for earlier in ("oct3", "oct4"):
        require(
            0 <= reverse[earlier + "_nested"] <= reverse[earlier] <= reverse["items"]
        )
        require(reverse[earlier + "_nested"] <= reverse["amount_source"]["item"])
    require(reverse["oct3_nested"] <= sum(item_only["oct10"][k] for k in MATCHES))
    require(
        sum(reverse["starts"].values())
        == sum(reverse["amount_source"].values())
        == reverse["items"]
    )


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--replay", type=Path)
    cli.add_argument("--write", action="store_true")
    args = cli.parse_args()
    if args.write and not args.replay:
        cli.error("--write needs --replay")
    result = build(args.replay) if args.replay else json.loads(OUT.read_text())
    verify(result)
    if args.write:
        OUT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    elif args.replay:
        require(json.loads(OUT.read_text()) == result)
    print("Verified", result["total"]["counts"]["watches"], "simulated observations")


if __name__ == "__main__":
    main()
