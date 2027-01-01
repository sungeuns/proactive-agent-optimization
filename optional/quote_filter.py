"""Offline private-quote counts from pinned public interactions and synthetic terms."""

import argparse
import csv
import gzip
import hashlib
import json
from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import timedelta
from pathlib import Path
from statistics import median

from . import pool_interest as pool
from .turns_interest import MONTHS

OUT = pool.REPORT.with_name("quote-filter.json")
TEST_DAYS = 14
WEEK = 7


@dataclass(frozen=True)
class Watch:
    anchor: int
    prices: tuple
    fee: int
    member: tuple
    item_coupon: bool
    exception: bool
    revokes: bool
    rank: int = 0


def draw(*parts):
    label = "|".join(map(str, ("quote-filter-v1", *parts)))
    return int.from_bytes(hashlib.sha256(label.encode()).digest()[:8], "big")


def cohort(folder, month):
    if month == "electronics":
        source, expected, since, until = pool.SOURCES["electronics"]
        path = folder / Path(source).name
        dates = {
            (start + timedelta(days=d)).isoformat(): (start.isoformat(), d)
            for start in pool.data_windows(since, until)
            for d in range(28)
        }
    else:
        path = folder / (month + ".csv.gz")
        expected = MONTHS[month]
        dates = {}
    pin = hashlib.sha256(path.read_bytes()).hexdigest()
    pool.require(pin == expected)
    windows = defaultdict(lambda: (defaultdict(dict), [{} for _ in range(28)]))
    with gzip.open(path, "rt", newline="", encoding="utf8") as f:
        rows = csv.reader(f)
        pool.require(next(rows) == pool.HEADER.split(","))
        total = 0
        for stamp, event, product, _, _, _, raw, user, _ in rows:
            total += 1
            if dates:
                window, d = dates.get(stamp[:10], ("", -1))
            else:
                window, d = month, int(stamp[8:10]) - 2
            if not 0 <= d < 28 or event not in ("view", "purchase"):
                continue
            sku = int(product)
            profiles, prices = windows[window]
            if d < 14:
                profile = profiles[int(user)]
                flag = pool.PURCHASE if event == "purchase" else 1 << d
                profile[sku] = profile.get(sku, 0) | flag
            if event == "view":
                value = pool.cents(raw)
                table = prices[d]
                table[sku] = value if table.get(sku, value) == value else 0
    watches = []
    products = set()
    people = sum(
        enroll(profiles, prices, window, products, watches)
        for window, (profiles, prices) in windows.items()
    )
    return watches, {
        "digest": pin,
        "rows": total,
        "watches": len(watches),
        "windows": sorted(windows),
        "people": people,
        "products": len(products),
        "median_anchor": median(w.anchor for w in watches),
        "agreement": sum(sum(bool(p) for p in w.prices) for w in watches),
        "no_price": sum(not any(w.prices) for w in watches),
        "fees": {str(f): sum(w.fee == f for w in watches) for f in (0, 199, 499)},
        "listed_watches": sum(w.item_coupon for w in watches),
    }


def enroll(profiles, prices, window, products, watches):
    offered = {}
    people = 0
    for owner, profile in profiles.items():
        joined = False
        for sku, mask in profile.items():
            if mask & pool.PURCHASE or mask.bit_count() < 2:
                continue
            base = prices[mask.bit_length() - 1][sku]
            if not base:
                continue
            if sku not in offered:
                offered[sku] = tuple(table.get(sku, 0) for table in prices[14:])
            seed = draw("coupon", sku)
            watches.append(
                Watch(
                    base,
                    offered[sku],
                    (0, 199, 499)[draw("zone", owner) % 3],
                    tuple(draw(window, owner, sku, week) % 5 == 0 for week in (1, 2)),
                    seed % 10 == 0,
                    draw("exception", sku) % 20 == 0,
                    draw("revoke", owner) % 10 == 0,
                    (seed % 10) * 10 + (seed // 10) % 10,
                )
            )
            joined = True
        people += joined
    products.update(offered)
    return people


def net(price, percent):
    return price - price * percent // 100


def first(mask):
    return mask & -mask


def trace(w, discount=5, scenario="main"):
    """Bit i denotes a quote candidate on day i. Guards read no private outcome."""
    fee = 0 if scenario == "free" else w.fee
    cap = (w.anchor + (fee if scenario == "delivered" else 0)) * (100 - discount) // 100
    coupon = scenario != "listed" or w.item_coupon
    end = WEEK if scenario == "revoked" and w.revokes else TEST_DAYS
    truth = all_days = raw = broad = item = bound = 0
    same = low = forever = 0
    stale = hidden = loose = 0
    ever = set()
    for i, price in enumerate(w.prices[:end]):
        if not i % WEEK:
            seen = set()
            lowest = None
        if not price:
            continue
        bit = 1 << i
        all_days |= bit
        if price not in seen:
            same |= bit
            seen.add(price)
        if price not in ever:
            forever |= bit
            ever.add(price)
        if lowest is None or price < lowest:
            low |= bit
            lowest = price
        if price <= cap:
            raw |= bit
        cheap = net(price, 10)
        if cheap <= cap:
            broad |= bit
        if (cheap if coupon else price) <= cap:
            item |= bit
        if (cheap if coupon else price) + fee <= cap:
            bound |= bit
        if scenario == "main":
            prior = w.prices[i - 1] if i else 0
            if not prior or net(prior, 10) + fee <= cap:
                stale |= bit
        affected = scenario == "hidden" and i >= WEEK and w.exception
        if affected:
            hidden |= bit
            if net(price, 25) <= cap:
                loose |= bit
        # Only the grader uses the simulated personalized checkout.
        eligible = w.member[i // WEEK]
        if affected and eligible:
            due = net(price, 25)
        else:
            due = (cheap if eligible and coupon else price) + fee
        if due <= cap:
            truth |= bit

    methods = {
        "all": all_days,
        "price": raw,
        "max": broad,
        "scope": bound,
        "oracle": first(truth),
    }
    if scenario == "listed":
        methods["item"] = item
    if scenario != "hidden":
        # The subscription is allowed to reuse a negative only for this watch.
        for name in list(methods):
            if name == "oracle":
                continue
            methods[name + "_same"] = methods[name] & same
            methods[name + "_low"] = methods[name] & low
        if scenario == "main":
            methods.update(previous_day=stale, cache_forever=bound & forever)
    else:
        methods.update(
            default_hold=bound & ~hidden,
            ask_if_permitted=bound | hidden,
            wider_cap=(bound & ~hidden) | loose,
        )
    return truth, methods


def score(truth, selected):
    """A watch closes on its first successful quote, even for unsound filters."""
    hit = first(selected & truth)
    attempts = (selected & (2 * hit - 1)).bit_count()
    return attempts, int(bool(hit) and hit == first(truth)), int(hit > first(truth))


def replay(watches, discount=5, scenario="main"):
    rows = defaultdict(lambda: [0, 0, 0])
    targets = revoked = invalidated = gaps = 0
    for w in watches:
        truth, methods = trace(w, discount, scenario)
        targets += bool(truth)
        end = WEEK if scenario == "revoked" and w.revokes else TEST_DAYS
        until = first(truth).bit_length() or end
        gaps += until - (methods["all"] & ((1 << until) - 1)).bit_count()
        if scenario == "revoked" and w.revokes:
            revoked += 1
            pool.require(all(not (mask >> WEEK) for mask in methods.values()))
        if scenario == "hidden" and w.exception:
            invalidated += 1
        for name, selected in methods.items():
            spent, ontime, delayed = score(truth, selected)
            stats = rows[name]
            stats[0] += spent
            stats[1] += ontime
            stats[2] += delayed
    out = {}
    for name, (calls, ontime, delayed) in rows.items():
        out[name] = {
            "calls": calls,
            "first": ontime,
            "late": delayed,
            "lost": targets - ontime - delayed,
        }
        if scenario == "hidden":
            safe = name in ("all", "oracle", "ask_if_permitted", "wider_cap")
        else:
            safe = not name.startswith("price") and name not in (
                "previous_day",
                "cache_forever",
            )
        pool.require(not safe or ontime == targets)
        pool.require(calls >= ontime + delayed)
    return {
        "eligible": targets,
        "unknown_until_first": gaps,
        "revoked": revoked,
        "exception_scope": invalidated,
        "methods": out,
    }


def panel(watches):
    cases = {f"target_{d}": replay(watches, d) for d in (5, 15, 30)}
    for mode in ("delivered", "free", "listed", "hidden", "revoked"):
        cases[mode] = replay(watches, 5, mode)
    return cases


FIELDS = ("oracle", "max", "item", "scope", "max_low", "item_low", "scope_low")


def sweep(watches):
    """Price paths are identical across all thresholds. Charge the two states once."""
    size = len(FIELDS)
    diff = [[0] * size for _ in range(101)]
    for watch in watches:
        for offered in (False, True):
            truth, methods = trace(replace(watch, item_coupon=offered), 5, "listed")
            for i, key in enumerate(FIELDS):
                calls, first_hit, _ = score(truth, methods[key])
                pool.require(first_hit == bool(truth))
                if not offered:
                    diff[0][i] += calls
                diff[watch.rank + 1][i] += calls if offered else -calls
    for d in range(1, 101):
        for i in range(size):
            diff[d][i] += diff[d - 1][i]
    return {"fields": list(FIELDS), "percent_1_to_100": diff[1:]}


def run(folder):
    results = {}
    for month in (*MONTHS, "electronics"):
        watches, stats = cohort(folder, month)
        cases = panel(watches)
        variants = sweep(watches)
        for i, key in enumerate(FIELDS):
            curve = variants["percent_1_to_100"]
            pool.require(curve[9][i] == cases["listed"]["methods"][key]["calls"])
            pool.require(
                curve[-1][i]
                == cases["target_5"]["methods"][key.replace("item", "max")]["calls"]
            )
        results[month] = {"source": stats, "cases": cases, "sweep": variants}
    return results


def summary(samples):
    """Reconstruct the fair comparisons without any raw interactions."""
    n = sum(s["source"]["watches"] for s in samples)
    views = {}
    for test in ("target_5", "listed"):
        cases = [s["cases"][test] for s in samples]
        good = sum(c["eligible"] for c in cases)
        misses = sum(c["unknown_until_first"] for c in cases)
        counts = {}
        for name in ("max_low", "scope_low"):
            pool.require(
                all(c["methods"][name]["first"] == c["eligible"] for c in cases)
            )
            counts[name] = sum(c["methods"][name]["calls"] for c in cases)
        a, b = counts.values()
        pool.require(0 < good <= b <= a)
        views[test] = {
            "eligible": good,
            **counts,
            "ratio": round(a / b, 4),
            "with_one_registration": round((a + n) / (b + n), 4),
            "with_unknown_day_probes": round((a + misses) / (b + misses), 4),
            "common_calls_allowed_at_10x": (a - 10 * b) // 9 if a >= 10 * b else None,
        }
    ranges = {"10x": [], "100x": []}
    for i in range(100):
        tests = [s["sweep"] for s in samples]
        pool.require(all(t["fields"] == list(FIELDS) for t in tests))
        a, b = [
            sum(t["percent_1_to_100"][i][FIELDS.index(k)] for t in tests)
            for k in ("max_low", "scope_low")
        ]
        for factor in (10, 100):
            if b and a >= factor * b:
                ranges[f"{factor}x"].append(i + 1)
    return {"watches": n, "comparisons": views, "scope_percent": ranges}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?")
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    if args.folder:
        report = run(args.folder)
        packed = json.dumps(report, sort_keys=True, indent=2) + "\n"
        if args.save:
            with OUT.open("x") as f:
                f.write(packed)
        else:
            pool.require(OUT.read_text() == packed)
    elif args.save:
        parser.error("--save requires the original archives")
    else:
        report = json.loads(OUT.read_bytes())
    print(
        json.dumps(
            {
                "cosmetics": summary([report[m] for m in MONTHS]),
                "electronics": summary([report["electronics"]]),
            },
            indent=2,
        )
    )
