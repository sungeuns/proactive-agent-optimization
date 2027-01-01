"""Offline launch-time-only forecasts and bounded public read replay."""

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from datetime import datetime, timezone
from itertools import groupby, pairwise
from pathlib import Path

from . import agenda_history as agenda
from . import resend_history as raw
from .store_prices import EVENTS

ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / "research/launch-history-plan.ko.md"
OUT = ROOT / "results/launch-history.json"
FILES = tuple(f"citymarketshops-{i}.csv" for i in (675, 681, 682, 689, 695, 696))
WEEK = raw.WEEK
FIRST = int(datetime(2026, 11, 16, tzinfo=timezone.utc).timestamp())
WIDTHS = (100, 1000, 1000000)


def require(ok):
    if not ok:
        raise ValueError("Launch history mismatch")


def bulletin(path):
    snap, prices = agenda.bulletin(path)
    stores = {k[:2] for k in snap.offers if k not in snap.blocked}
    rows = []
    for (k, sku), (price, source) in prices.items():
        offer = snap.offers[k]
        if offer.end > snap.day:
            rows.append(((k[:2], sku, offer.start), price, source))
    return snap.day, stores, rows


def forecasts(bulletins, broad=False):
    prior = defaultdict(set)
    result = []
    for (day, stores, old), (next_day, later_stores, active) in pairwise(bulletins):
        require(day < next_day)
        shared = stores & later_stores
        current = defaultdict(set)
        later = defaultdict(set)
        for key, price, kind in old:
            if (broad or kind == "item") and day < key[2]:
                prior[key].add(price)
                if key[0] in shared and key[2] <= next_day:
                    current[key].add(price)
        for key, price, kind in active:
            if (
                (broad or kind == "item")
                and key[0] in shared
                and day < key[2] <= next_day
            ):
                later[key].add(price)
        due = {k for k in prior if k[0] in shared and day < k[2] <= next_day}
        both = current.keys() & later.keys()
        result.append(
            {
                "day": str(day),
                "next_day": str(next_day),
                "stores": len(shared),
                "latest": len(current),
                "ever": len(due),
                "observed": len(later),
                "matched": len(both),
                "ever_matched": len(due & later.keys()),
                "price_matched": sum(
                    len(current[k]) == 1 and current[k] == later[k] for k in both
                ),
                "observed_starts": Counter(str(k[2]) for k in later),
                "announced_starts": Counter(str(k[2]) for k in current),
                "matched_starts": Counter(str(k[2]) for k in both),
                "branch_peak": max(
                    Counter((k[0], k[2]) for k in later).values(), default=0
                ),
            }
        )
    return result


def cohort(table, start, threshold):
    """Time and item only in schedule. Never use a future price to prioritise."""
    enrolled = []
    starts = []
    changes = []
    offers = []
    first = {}
    previous = []
    actual_cuts = 0
    for product, history in table.items():
        last = None
        at_enrolment = None
        for t, p, b in history:
            if t >= start + WEEK:
                break
            if t < start:
                at_enrolment = p if p == b else None
                if t >= start - WEEK and last and last[0] == last[1] and 0 < p < b:
                    previous.append((t + WEEK, product))
            elif at_enrolment is None:
                break
            else:
                changes.append((t, product))
                if 0 < p < b:
                    offers.append((t, product))
                    if last[0] == last[1]:
                        starts.append((t, product))
                        actual_cuts += int(p < last[0])
                    if p * 100 <= at_enrolment * threshold:
                        first.setdefault(product, t)
            last = (p, b)
        if at_enrolment:
            enrolled.append(product)
    enrolled.sort()
    ids = set(enrolled)
    return (
        enrolled,
        sorted(changes),
        sorted(offers),
        sorted(starts),
        first,
        sorted((t, i) for t, i in previous if i in ids),
        actual_cuts,
    )


def pages(n, width):
    return (n + width - 1) // width


def forecast(at, launches, width, ttl, refresh=True, one=False):
    """Page each independent publication. Half-open forecast and eligibility windows."""
    period = ttl * 3600
    rows = defaultdict(list)
    for t, item in launches:
        period_index = (t - at) // period
        if refresh or period_index == 0:
            rows[period_index].append((t, item))
    selected = []
    gets = 0
    for i in range(pages(WEEK, period) if refresh else 1):
        take = rows[i][:width] if one else rows[i]
        gets += max(1, pages(len(take), width))
        selected.extend(take)
    return gets, selected


def dispatch(rows, first, width, *, limit=None, empty=0):
    """Prices for public lists. 'empty' counts all required slot polls incl. empty ones."""
    positions = Counter()
    gets = hits = 0
    for t, i in rows:
        n = positions[t]
        if limit is not None and n >= width * limit:
            continue
        positions[t] += 1
        gets += int(n % width == 0)
        hits += int(first.get(i) == t)
    return {
        "reads": gets + max(0, empty - len(positions)),
        "hits": hits,
        "prices": sum(positions.values()),
    }


def measure(at, ticks, data, width):
    ids, changes, offers, starts, first, previous, _ = data
    base = pages(len(ids), width)
    n = len(ticks)
    stats = {
        "full": {"reads": base * n, "hits": len(first), "prices": len(ids) * n},
        "changes": dispatch(changes, first, width, empty=n),
        "discount_changes": dispatch(offers, first, width, empty=n),
    }
    for key, ttl, refresh, one in (
        ("week", 168, True, False),
        ("day", 24, True, False),
        ("six", 6, True, False),
        ("first_day", 24, False, False),
        ("one_sheet", 168, True, True),
    ):
        cost, selected = forecast(at, starts, width, ttl, refresh, one)
        stats[key] = dict(dispatch(selected, first, width), calendar=cost)
    # A generous all-week watch set based on prior-week launch IDs alone.
    repeat_ids = {i for _, i in previous}
    stats["repeat"] = {
        "reads": n * pages(len(repeat_ids), width),
        "hits": len(repeat_ids & first.keys()),
        "prices": n * len(repeat_ids),
    }
    for limit in (1, 60, 600):
        # Rotating full catalogue. Start offset is deterministic and independent of truth.
        pos = {v: i for i, v in enumerate(ids)}
        slots = {t: i for i, t in enumerate(ticks)}
        visible = min(len(ids), width * limit)
        hits = sum(
            (pos[i] - slots[t] * width * limit) % len(ids) < visible
            for i, t in first.items()
        )
        stats[f"full_{limit}"] = {
            "reads": n * min(limit, base),
            "hits": hits,
            "prices": n * visible,
        }
        stats[f"week_{limit}"] = dict(
            dispatch(starts, first, width, limit=limit),
            calendar=stats["week"]["calendar"],
        )
        stats[f"discount_changes_{limit}"] = dispatch(
            offers, first, width, empty=n, limit=limit
        )
    return stats


def packed_size(starts):
    """ASCII compact JSON array of [instant,[integer ids]] with a trailing LF."""
    body = [
        [t, [i for _, i in rows]] for t, rows in groupby(starts, key=lambda x: x[0])
    ]
    return len(json.dumps(body, separators=(",", ":"))) + 1


def byte_sheet(starts, first, width=100, budget=4096):
    lo, hi = 0, min(len(starts), budget // 2) + 1
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if packed_size(starts[:mid]) <= budget:
            lo = mid
        else:
            hi = mid
    return dict(
        dispatch(starts[:lo], first, width),
        used=packed_size(starts[:lo]),
        all_bytes=packed_size(starts),
    )


def small(at, ticks, data, size, width=100):
    """One local observer per consecutive public block, no sharing or early stop."""
    require(1 <= size <= width)
    ids, _, offers, starts, first, _, _ = data
    which = {product: i // size for i, product in enumerate(ids)}
    groups = pages(len(ids), size)
    wakes = {(t, which[i]) for t, i in starts}
    change_wakes = {(t, which[i]) for t, i in offers}
    total = groups * len(ticks)
    stats = {
        "groups": groups,
        "poll": total,
        "price_gets": len(wakes),
        "groups_without_start": groups - len({g for _, g in wakes}),
        "hits": sum((t, which[i]) in wakes for i, t in first.items()),
        "if_all_discount_changes": len(change_wakes),
    }
    for hours in (168, 24, 6):
        n = pages(WEEK, hours * 3600)
        per = Counter((which[i], (t - at) // (hours * 3600)) for t, i in starts)
        reads = n * groups + sum(pages(k, width) - 1 for k in per.values())
        stats[f"calendar_{hours}"] = reads
    return stats


def shop_clock(at, ticks, data):
    """The public clock is shop-wide, and is not an assertion about a SKU."""
    ids, _, offers, _, first, _, _ = data
    controls = {}
    for label, when in [
        (key, int(datetime.fromisoformat(begin).timestamp()))
        for key, (begin, _) in EVENTS.items()
    ] + [("thursday", at + 90 * 3600)]:
        if at <= when < at + WEEK:
            observed = next((t for t in ticks if t >= when), None)
            require(observed is not None)
            offers_now = sum(t == observed for t, i in offers)
            controls[label] = {
                "due": raw.stamp(when),
                "observed": raw.stamp(observed),
                "hits": sum(t == observed for t in first.values()),
                "full100": pages(len(ids), 100),
                "discount_changes100": max(1, pages(offers_now, 100)),
                "discount_rows": offers_now,
            }
    return controls


def period(table, counts, at, threshold):
    data = cohort(table, at, threshold)
    ids, changes, offers, starts, first, previous, cuts = data
    ticks = sorted(t for t in counts if at <= t < at + WEEK)
    waves = Counter(t for t, _ in starts)
    peak = max(waves, key=waves.get, default=None)
    return {
        "enrolled": len(ids),
        "slots": len(ticks),
        "changes": len(changes),
        "discount_changes": len(offers),
        "launches": len(starts),
        "cuts": cuts,
        "first": len(first),
        "prior_week_launches": len(previous),
        "peak": raw.stamp(peak) if peak else None,
        "peak_rows": waves[peak],
        "peak_first": Counter(first.values())[peak],
        "launch_slots": len(waves),
        "compact": byte_sheet(starts, first),
        "controls": shop_clock(at, ticks, data),
        "panels": {str(k): small(at, ticks, data, k) for k in (1, 10, 100)},
        "by_rows": {str(w): measure(at, ticks, data, w) for w in WIDTHS},
    }


def replay(archive, folder):
    bulletins = [bulletin(folder / name) for name in FILES]
    table, counts = raw.read_steam(archive)
    numeric = {int(i): h for i, h in table.items()}
    require(len(numeric) == len(table))
    return {
        "plan": hashlib.sha256(PLAN.read_bytes()).hexdigest(),
        "sources": {"MX": raw.STEAM, **{f: agenda.promos.SHA[f] for f in FILES}},
        "direct": forecasts(bulletins),
        "broad": forecasts(bulletins, True),
        "apps": len(table),
        "records": sum(counts.values()),
        "ticks": len(counts),
        "weeks": {
            str(p): {
                raw.stamp(at)[:10]: period(numeric, counts, at, p)
                for at in range(FIRST, FIRST + 5 * WEEK, WEEK)
            }
            for p in (80, 50)
        },
    }


def check(d):
    require(d["plan"] == hashlib.sha256(PLAN.read_bytes()).hexdigest())
    require(
        d["sources"] == {"MX": raw.STEAM, **{f: agenda.promos.SHA[f] for f in FILES}}
    )
    require((d["apps"], d["records"], d["ticks"]) == (184836, 418939, 141))
    for name in ("direct", "broad"):
        pairs = d[name]
        require(len(pairs) == len(FILES) - 1)
        for row in pairs:
            require(
                row["price_matched"]
                <= row["matched"]
                <= min(row["latest"], row["ever_matched"])
            )
            require(row["ever_matched"] <= min(row["observed"], row["ever"]))
            for field, key in (
                ("latest", "announced_starts"),
                ("matched", "matched_starts"),
                ("observed", "observed_starts"),
            ):
                require(sum(row[key].values()) == row[field])
    for p in ("50", "80"):
        weeks = d["weeks"][p]
        require(set(weeks) == {raw.stamp(FIRST + i * WEEK)[:10] for i in range(5)})
        for day, w in weeks.items():
            require(w["cuts"] <= w["launches"] <= w["discount_changes"] <= w["changes"])
            require(w["first"] <= min(w["enrolled"], w["discount_changes"]))
            require(w["first"] <= d["weeks"]["80"][day]["first"])
            require(w["peak_rows"] <= w["launches"] and w["peak_first"] <= w["first"])
            require(
                w["compact"]["used"] <= 4096 and w["compact"]["prices"] <= w["launches"]
            )
            for control in w["controls"].values():
                require(
                    control["due"] <= control["observed"]
                    and control["hits"] <= min(control["discount_rows"], w["first"])
                )
                require(control["full100"] == pages(w["enrolled"], 100))
                require(
                    control["discount_changes100"]
                    == max(1, pages(control["discount_rows"], 100))
                )
            for width in WIDTHS:
                r = w["by_rows"][str(width)]
                require(r["full"]["reads"] == pages(w["enrolled"], width) * w["slots"])
                require(
                    r["full"]["hits"]
                    == r["changes"]["hits"]
                    == r["discount_changes"]["hits"]
                    == w["first"]
                )
                require(r["week"]["calendar"] == max(1, pages(w["launches"], width)))
                require(r["week"]["prices"] == w["launches"])
                require(r["week"]["hits"] == w["by_rows"]["100"]["week"]["hits"])
                require(r["changes"]["prices"] == w["changes"])
                require(r["discount_changes"]["prices"] == w["discount_changes"])
                require(r["full"]["prices"] == w["slots"] * w["enrolled"])
                require(r["one_sheet"]["calendar"] == 1)
                require(r["one_sheet"]["hits"] <= r["week"]["hits"])
                require(r["first_day"]["hits"] <= r["week"]["hits"])
                for cap in (1, 60, 600):
                    require(r[f"week_{cap}"]["calendar"] == r["week"]["calendar"])
                    for key in ("week", "discount_changes", "full"):
                        require(r[f"{key}_{cap}"]["reads"] <= cap * w["slots"])
                require(r["one_sheet"]["prices"] == min(width, w["launches"]))
                for key in ("day", "six"):
                    require(r[key]["calendar"] >= r["week"]["calendar"])
                    for label in ("hits", "reads", "prices"):
                        require(r[key][label] == r["week"][label])
                for v in r.values():
                    require(0 <= v["hits"] <= min(w["first"], v["prices"]))
                    require(v["prices"] <= width * v["reads"])
                for prefix in ("full", "week", "discount_changes"):
                    for field in ("hits", "reads"):
                        seq = [r[f"{prefix}_{i}"][field] for i in (1, 60, 600)] + [
                            r[prefix][field]
                        ]
                        if prefix != "full" or field == "reads":
                            require(seq == sorted(seq))
            for k in (1, 10, 100):
                panel = w["panels"][str(k)]
                require(panel["groups"] == pages(w["enrolled"], k))
                require(
                    panel["price_gets"]
                    <= panel["if_all_discount_changes"]
                    <= panel["poll"]
                )
                require(panel["hits"] <= w["first"])
                require(panel["poll"] == panel["groups"] * w["slots"])
                for hours in (6, 24, 168):
                    require(
                        panel[f"calendar_{hours}"] >= panel["groups"] * (168 // hours)
                    )
                require(panel["hits"] >= w["by_rows"]["100"]["week"]["hits"])
            require(w["panels"]["1"]["hits"] == w["by_rows"]["100"]["week"]["hits"])
            require(w["panels"]["1"]["price_gets"] == w["launches"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--replay", nargs=2, type=Path, metavar=("STEAM_ZIP", "CITY_DIR")
    )
    parser.add_argument("--save", action="store_true")
    opts = parser.parse_args()
    if opts.save and not opts.replay:
        parser.error("--save requires --replay")
    result = replay(*opts.replay) if opts.replay else json.loads(OUT.read_text())
    check(result)
    if opts.save:
        OUT.write_text(json.dumps(result, sort_keys=True, indent=2) + "\n")
    elif opts.replay:
        require(result == json.loads(OUT.read_text()))
    print("Launch history verified")
