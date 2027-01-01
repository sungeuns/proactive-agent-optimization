"""Replay seller-day snapshots with private, fixed-scope refresh decisions."""

import argparse
import gzip
import hashlib
import json
from collections import Counter, defaultdict
from fractions import Fraction
from functools import lru_cache
from itertools import groupby
from math import comb
from pathlib import Path

from . import lantern_tag_panel as prior
from . import patrol_history as patrol

OUT = patrol.OUT.with_name("lantern-bell-panel.json")
PLAN = patrol.PLAN.with_name("lantern-bell-panel-plan.ko.md")
PIN = "83c2a1a586419926d9bf1ecdd3908c18572b189c5f908adf0f6f5a980001c95d"
STRIDES = (1, 3, 6)
WIDTHS = (4, 16)
SIZES = (1, 3, 5, 10, 20, 26, 50, 100, "all")


def require(condition):
    if not condition:
        raise ValueError("Inconsistent public snapshot evidence")


def calendar_index(rows, lo, hi):
    by_seller = defaultdict(lambda: defaultdict(dict))
    missing = set()
    available = defaultdict(set)
    seen = set()
    for product, stream in groupby(rows, key=lambda row: row[1]):
        code = int(product)
        require(code not in seen)
        seen.add(code)
        for day, (_, offers, _) in patrol.parse(stream).items():
            if lo <= day <= hi:
                available[day].add(code)
                for seller, record in offers.items():
                    if isinstance(record, str):
                        missing.add((seller, day, code))
                    else:
                        by_seller[seller][day][code] = record
    return by_seller, available, missing


def classify(old, new):
    if old[2:] != new[2:]:
        return "flags"
    if old[0] != new[0]:
        return "price" if old[1] == new[1] else "both"
    if old[1] != new[1]:
        return "shipping"
    return "stable"


def movements(week, day_counts, absences):
    """Public slots are assigned at first observation. A hole never shifts others."""
    slots = {}
    last = {}
    previous = {}
    for index, items in enumerate(week):
        for key in sorted(items.keys() - slots.keys()):
            slots[key] = len(slots)
        if index:
            counts = day_counts[index]
            counts["removed"] += len(previous.keys() - items.keys())
            counts["previous"] += len(previous)
            counts["current"] += len(items)
            for key, value in items.items():
                if key in previous:
                    label = classify(previous[key], value)
                elif key in last:
                    then, record = last[key]
                    label = "return_equal" if value == record else "return_changed"
                    absences[index - then - 1, label] += 1
                else:
                    label = "first"
                counts[label] += 1
        last.update({k: (index, v) for k, v in items.items()})
        previous = items
    return slots


def first_window(week):
    """Count the first observed 5% window only for fully visible fixed-flag items."""
    result = Counter()
    for code, base in week[0].items():
        values = [day.get(code) for day in week[1:]]
        if any(x is None for x in values):
            result["gap"] += 1
            continue
        if any(x[2:] != base[2:] for x in values):
            result["flags"] += 1
            continue
        result["complete"] += 1
        cap = (base[0] + base[1]) * 95 // 100
        hits = [v[0] + v[1] <= cap for v in values]
        if not any(hits):
            continue
        start = hits.index(True)
        stop = next((i for i in range(start, 6) if not hits[i]), 6)
        result["first"] += 1
        result["start_" + str(start + 1)] += 1
        for stride in STRIDES:
            if any((i + 1) % stride == 0 for i in range(start, stop)):
                result["found_" + str(stride)] += 1
    return result


def schedule(week, slots, stride):
    course = Counter()
    previous = week[0]
    calls = Counter()
    volume = Counter()
    active = modified = edits = batches = 0
    pages = Counter()
    for index in range(stride, 7, stride):
        items = week[index]
        changed = [k for k, v in items.items() if previous.get(k) != v]
        active += len(items)
        if items != previous:
            modified += len(items)
        edits += len(changed)
        course.update(k for k in changed if k in week[0])
        if changed:
            batches += 1
            for size in WIDTHS:
                pages[size] += (len(changed) + size - 1) // size
                groups = {slots[k] // size for k in changed}
                calls[size] += len(groups)
                volume[size] += sum(slots[k] // size in groups for k in items)
        previous = items
    counts = Counter(course.values())
    counts[0] = len(week[0]) - len(course)
    return (
        len(week[0]),
        *(counts[i] for i in range(6 // stride + 1)),
        edits,
        *(calls[size] for size in WIDTHS),
        *(volume[size] for size in WIDTHS),
        active,
        modified,
        batches,
        *(pages[size] for size in WIDTHS),
    )


def sample(rows, run):
    lo, hi = map(prior.day_number, patrol.WINDOWS[int(run)])
    sellers, available, missing = calendar_index(rows, lo, hi)
    blocks = (hi - lo + 1) // 7
    visits = defaultdict(Counter)
    capacity = Counter()
    returns = Counter()
    hit = Counter()
    hist = {s: Counter() for s in STRIDES}
    retained = Counter()
    audit = Counter(
        valid=sum(len(v) for dates in sellers.values() for v in dates.values()),
        seller_count=len(sellers),
        days=len(available),
        blocks=blocks,
        unused=(hi - lo + 1) % 7,
    )
    weeks = defaultdict(Counter)
    for number in range(blocks):
        start = lo + 7 * number
        global_gap = any(start + d not in available for d in range(7))
        audit["incomplete_calendar"] += global_gap
        for seller, timeline in sellers.items():
            first = timeline.get(start)
            if not first:
                continue
            audit["anchor"] += 1
            for k in SIZES:
                if k == "all" or k <= len(first):
                    weeks[str(k)]["anchors"] += 1
            if global_gap:
                audit["missing_calendar"] += 1
                continue
            if not all(start + d in timeline for d in range(1, 7)):
                audit["missing_seller"] += 1
                continue
            audit["eligible"] += 1
            week = [timeline[start + d] for d in range(7)]
            audit["anchor_items"] += len(first)
            for k in SIZES:
                if k == "all" or k <= len(first):
                    retained[k, seller] += 1
            slots = movements(week, visits, returns)
            hit.update(first_window(week))
            for day in range(1, 7):
                if len(first) >= 26:
                    capacity[
                        sum(week[day - 1].get(k) != v for k, v in week[day].items())
                    ] += 1
                for code in week[day - 1].keys() - week[day].keys():
                    reason = (
                        "no_product_observation"
                        if code not in available[start + day]
                        else "invalid"
                        if (seller, start + day, code) in missing
                        else "no_seller_offer"
                    )
                    audit[reason] += 1
            for stride in STRIDES:
                hist[stride][schedule(week, slots, stride)] += 1
    for (k, _), n in retained.items():
        weeks[str(k)]["sellers"] += 1
        weeks[str(k)]["weeks"] += n
    return {
        "audit": audit,
        "capacity_26": [[size, n] for size, n in sorted(capacity.items())],
        "retained": weeks,
        "opportunities": hit,
        "days": {str(k): v for k, v in visits.items()},
        "returns": [[gap, label, n] for (gap, label), n in sorted(returns.items())],
        "histograms": {
            str(k): [[*shape, n] for shape, n in sorted(entries.items())]
            for k, entries in hist.items()
        },
    }


def source(path):
    with gzip.open(path, "rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    require(digest == prior.verify()["source"]["daily_sha256"])
    panels = {}
    with gzip.open(path, "rb") as f:
        rows = (line.rstrip(b"\n").split(b"\t") for line in f)
        for key, stream in groupby(rows, key=lambda row: row[0]):
            run = key.decode()
            if run == "#":
                continue
            require(run in ("1", "2") and run not in panels)
            panels[run] = sample(stream, run)
    return {"daily_sha256": digest, "panels": panels}


def extent(hist, k, high=False):
    total = 0
    for i in reversed(range(len(hist))) if high else range(len(hist)):
        chosen = min(k, hist[i])
        total += i * chosen
        k -= chosen
        if not k:
            break
    require(k == 0)
    return total


@lru_cache(maxsize=20000)
def chance(hist, k, limit):
    """Exact fraction of k-subsets whose total extra reads fit a given limit."""
    if limit < 0 or extent(hist, k) > limit:
        return Fraction()
    if extent(hist, k, True) <= limit:
        return Fraction(1)
    states = {(0, 0): 1}
    for reads, n in enumerate(hist[1:], 1):
        if not n or reads > limit:
            continue
        options = [comb(n, take) for take in range(min(n, k, limit // reads) + 1)]
        pending = Counter()
        for (items, used), ways in states.items():
            for take, variants in enumerate(options):
                if items + take > k or used + reads * take > limit:
                    break
                pending[items + take, used + reads * take] += variants * ways
        states = pending
    fits = sum(ways * comb(hist[0], k - count) for (count, _), ways in states.items())
    return Fraction(fits, comb(sum(hist), k))


def record(out, weight, warm, cold, rows, baseline, initial):
    out["requests"] += weight * warm
    out["with_registration"] += weight * (warm + cold)
    out["details"] += weight * rows
    out["tenfold_weeks"] += weight * (10 * warm <= baseline)
    out["tenfold_with_registration"] += weight * (
        10 * (warm + cold) <= baseline + initial
    )


def inline(out, weight, d, k, n, h):
    """A targeted request discloses the selected offer to its recipient."""
    expected = Fraction(k * sum(i * t for i, t in enumerate(h)), n)
    out["weeks_identifying_any_item"] += weight * (
        1 - Fraction(comb(h[0], k), comb(n, k))
    )
    out["identified_items"] += weight * Fraction(k * (n - h[0]), n)
    out["details"] += weight * expected
    out["requests"] += weight * (d + expected)
    out["with_registration"] += weight * (d + expected + 1 + k)
    out["best_requests"] += weight * (d + extent(h, k))
    out["worst_requests"] += weight * (d + extent(h, k, True))
    out["tenfold_weeks"] += weight * chance(h, k, d * k // 10 - d)
    out["tenfold_with_registration"] += weight * chance(
        h, k, (d + 1) * k // 10 - d - 1 - k
    )


def costs(hist, stride):
    d = 6 // stride
    results = {str(size): defaultdict(Counter) for size in SIZES}
    for row in hist:
        require(len(row) == d + 13 and all(type(n) is int and n >= 0 for n in row))
        n = row[0]
        h = tuple(row[1 : d + 2])
        (
            changes,
            four,
            sixteen,
            rows4,
            rows16,
            active,
            modified,
            batches,
            p4,
            p16,
            weight,
        ) = row[d + 2 :]
        require(n and weight and sum(h) == n)
        require(batches <= p16 <= p4 <= four and p16 <= sixteen)
        require(changes <= 4 * p4 and changes <= 16 * p16)
        require(sum(i * t for i, t in enumerate(h)) <= changes)
        require(
            batches <= d
            and batches
            <= sixteen
            <= four
            <= changes
            <= rows4
            <= rows16
            <= modified
            <= active
        )
        require(rows4 <= 4 * four and rows16 <= 16 * sixteen and active >= d)
        for size in SIZES:
            k = n if size == "all" else size
            if k > n:
                continue
            report = results[str(size)]
            base = report["base"]
            base["weeks"] += weight
            base["watched"] += weight * k
            base["naive"] += weight * d * k
            base["naive_with_registration"] += weight * (d + 1) * k
            base["full_rows"] += weight * active
            base["conditional_rows"] += weight * modified
            base["registration_rows"] += weight * n
            record(report["list_only"], weight, d, 1, 0, d * k, k)
            record(report["per_item"], weight, d + changes, 1 + n, changes, d * k, k)
            record(
                report["group4"], weight, d + four, 1 + (n + 3) // 4, rows4, d * k, k
            )
            record(
                report["group16"],
                weight,
                d + sixteen,
                1 + (n + 15) // 16,
                rows16,
                d * k,
                k,
            )
            record(report["all_changes"], weight, d + batches, 2, changes, d * k, k)
            record(
                report["pages4"], weight, d + p4, 1 + (n + 3) // 4, changes, d * k, k
            )
            record(
                report["pages16"],
                weight,
                d + p16,
                1 + (n + 15) // 16,
                changes,
                d * k,
                k,
            )
            inline(report["targeted"], weight, d, k, n, h)
    for report in results.values():
        if report:
            for key, v in report["targeted"].items():
                if isinstance(v, Fraction):
                    report["targeted"][key] = round(float(v), 6)
    return results


def analyze(data, reference):
    a = Counter(data["audit"])
    require(
        a["valid"] == reference["audit"]["valid"]
        and a["days"] == reference["audit"]["coverage"]
    )
    require(a["anchor"] == a["eligible"] + a["missing_seller"] + a["missing_calendar"])
    require(a["anchor_items"] >= a["eligible"] > 0)
    require(set(data["days"]) == set(map(str, range(1, 7))))
    total = Counter()
    last = a["anchor_items"]
    for i in range(1, 7):
        day = Counter(data["days"][str(i)])
        require(
            sum(
                day[key]
                for key in (
                    "stable",
                    "price",
                    "both",
                    "shipping",
                    "flags",
                    "first",
                    "return_equal",
                    "return_changed",
                )
            )
            == day["current"]
        )
        require(day["previous"] == last)
        require(
            day["previous"] + day["first"] + day["return_equal"] + day["return_changed"]
            == day["current"] + day["removed"]
        )
        total.update(day)
        last = day["current"]
    require(
        total["removed"]
        == sum(a[k] for k in ("no_product_observation", "invalid", "no_seller_offer"))
    )
    gaps = Counter()
    for gap, kind, n in data["returns"]:
        require(1 <= gap <= 5 and kind in ("return_equal", "return_changed") and n > 0)
        gaps[kind] += n
    for label in ("return_equal", "return_changed"):
        require(gaps[label] == total[label])
    hit = Counter(data["opportunities"])
    require(hit["gap"] + hit["flags"] + hit["complete"] == a["anchor_items"])
    require(hit["first"] == sum(hit["start_" + str(i)] for i in range(1, 7)))
    require(
        hit["complete"]
        >= hit["first"]
        == hit["found_1"]
        >= hit["found_3"]
        >= hit["found_6"]
    )
    all_costs = {}
    for stride in STRIDES:
        reports = costs(data["histograms"][str(stride)], stride)
        for size, report in reports.items():
            if report:
                stats = data["retained"][size]
                require(stats["weeks"] == report["base"]["weeks"])
                require(stats["anchors"] >= stats["weeks"] >= stats["sellers"] > 0)
        all_costs[str(stride)] = reports
    daily = all_costs["1"]["all"]
    require(daily["base"]["full_rows"] == total["current"])
    require(daily["base"]["watched"] == a["anchor_items"])
    require(daily["per_item"]["details"] == total["current"] - total["stable"])
    capacity = data["capacity_26"]
    daily_26 = all_costs["1"]["26"]
    require(sum(n for _, n in capacity) == 6 * daily_26["base"]["weeks"])
    require(sum(size * n for size, n in capacity) == daily_26["per_item"]["details"])
    limits = {}
    for cap in (2, 8, 32):
        limits[str(cap)] = {
            "over": sum(n for size, n in capacity if size > cap),
            "omitted": sum(max(0, size - cap) * n for size, n in capacity),
        }
    return {"events": total, "costs": all_costs, "capacity_26": limits}


def package(data):
    reference = prior.verify()["source"]
    require(data["daily_sha256"] == reference["daily_sha256"])
    require(set(data["panels"]) == set(reference["panels"]))
    return {
        "plan_sha256": patrol.digest(PLAN),
        "reference_sha256": prior.PIN,
        "credit": patrol.CREDIT,
        "source": data,
        "results": {
            k: analyze(v, reference["panels"][k]) for k, v in data["panels"].items()
        },
    }


def verify():
    require(patrol.digest(OUT) == PIN)
    doc = json.loads(OUT.read_bytes())
    require(OUT.read_bytes() == prior.canonical(package(doc["source"])))
    return doc


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", nargs="?", type=Path, const=patrol.CACHE)
    args = parser.parse_args()
    report = verify()
    if args.replay:
        require(
            prior.canonical(package(source(args.replay))) == prior.canonical(report)
        )
    for k, v in report["results"].items():
        print(k, v["events"], v["costs"]["1"]["20"])
