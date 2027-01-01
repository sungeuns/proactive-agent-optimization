"""Aggregate repeat interactions after price drops. Local files only, no session data."""

import argparse
import gzip
import hashlib
import json
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import date, timedelta
from functools import lru_cache
from itertools import groupby
from multiprocessing import get_context
from pathlib import Path

from . import handoff_history as old

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "results/measured/lantern-pledge-history.json"
PLAN = ROOT / "research/lantern-pledge-history-plan.ko.md"
PIN = "7cca6d49e6b09f7ad9f523790bfde630ccf9d9756a85246faa8144c189e83356"
CUTS = (5, 15, 30, 60, 300, 900, 1800, 3600)
COHORTS = ("prior", "present")
MODES = ("now", "return", "cart")
TYPES = {b"view": 0, b"cart": 1, b"purchase": 2}


def require(ok):
    if not ok:
        raise ValueError("Inconsistent pledge history")


def digest(path):
    with path.open("rb") as src:
        return hashlib.file_digest(src, "sha256").hexdigest()


def empty():
    return {
        "rows": 0,
        "drops": 0,
        "follow": 0,
        "changed": Counter(),
        **{
            name: {
                "drops": 0,
                "pairs": 0,
                "overlap": 0,
                "by_second": {str(d): Counter() for d in CUTS},
                "windows": {mode: Counter() for mode in MODES},
            }
            for name in COHORTS
        },
    }


def one(prices):
    known = set(prices) - {0}
    return next(iter(known)) if len(known) == 1 else 0


def classify(price, actual):
    return (
        "unknown"
        if not actual
        else "same"
        if actual == price
        else "dearer"
        if actual > price
        else "cheaper"
    )


def price_on(rows, t, events):
    return one(v for s, kind, v in rows if s == t and kind in events)


def windows(summary, rows, sale, price):
    matched = sale <= 3600 and price_on(rows, sale, {2}) == price
    for mode, events in (("now", None), ("return", {0, 1}), ("cart", {1})):
        start = 0
        if events:
            start = next((s for s, k, _ in rows if k in events), 3601)
            if start >= sale or price_on(rows, start, events) != price:
                continue
            summary[mode]["starts"] += 1
        if matched:
            if mode == "return" and sale < 300 and sale - start < 900:
                summary[mode]["both_300_900"] += 1
            for d in CUTS:
                if 0 < sale - start < d:
                    summary[mode][str(d)] += 1


def count_actors(totals, actors, later, price, changed):
    totals["drops"] += bool(actors)
    totals["pairs"] += len(actors)
    totals["windows"]["now"]["starts"] += len(actors)
    totals["overlap"] += int(changed and any(u in later for u in actors))
    for u in actors:
        if u not in later:
            continue
        rows = later[u]
        first = rows[0][0]
        status = classify(
            price, one(value for offset, _, value in rows if offset == first)
        )
        intent = next((off for off, event, _ in rows if event >= 1), 3601)
        sale = next((off for off, event, _ in rows if event == 2), 3601)
        windows(totals["windows"], rows, sale, price)
        for d in CUTS:
            if first <= d:
                counts = totals["by_second"][str(d)]
                counts["any"] += 1
                counts["edge"] += first == d
                counts[status] += 1
                counts["intent"] += intent <= d
                counts["purchase"] += sale <= d


def measure(rows, last, data):
    """One product, tuples are second, event index, temporary account, price in cents."""
    rows.sort()
    seconds, prices = [], []
    for sec, group in groupby(rows, key=lambda e: e[0]):
        raw = [p for _, kind, _, p in group if kind == 0]
        if raw:
            seconds.append(sec)
            prices.append(one(raw))
    for i, t in enumerate(seconds):
        price = prices[i]
        if (
            i == 0
            or t - seconds[i - 1] > 86400
            or not 0 < price <= prices[i - 1] * 95 // 100
            or t + 3660 > last
        ):
            continue
        data["drops"] += 1
        end = bisect_right(seconds, t + 3600, lo=i + 1)
        data["follow"] += end > i + 1
        changed = next((p for p in prices[i + 1 : end] if p and p != price), 0)
        if changed:
            diff = changed - price
            delta = data["changed"]
            delta["n"] += 1
            delta["up"] += diff > 0
            delta["over"] += changed > prices[i - 1] * 95 // 100
            delta["cents"] += diff
            delta["at_least_5"] += 100 * diff >= 5 * price
            delta["at_least_10"] += 100 * diff >= 10 * price
            delta["at_least_25"] += 100 * diff >= 25 * price
            delta["at_least_50"] += 100 * diff >= 50 * price
            delta["at_least_100"] += diff >= price
        seen = {}
        excluded = set()
        present = set()
        later = defaultdict(list)
        left = bisect_left(rows, (t - 86400,))
        right = bisect_left(rows, (t + 3601,), lo=left)
        for sec, kind, u, amount in rows[left:right]:
            if sec < t:
                if kind == 2:
                    excluded.add(u)
                elif kind == 0:
                    if u not in seen or seen[u][0] < sec:
                        seen[u] = (sec, set())
                    seen[u][1].add(amount)
            elif sec == t:
                excluded.add(u)
                if kind == 0 and amount == price:
                    present.add(u)
            else:
                later[u].append((sec - t, kind, amount))
        prior = {
            u
            for u, (_, values) in seen.items()
            if u not in excluded and price * 100 <= one(values) * 95
        }
        count_actors(data["prior"], prior, later, price, changed)
        count_actors(data["present"], present, later, price, changed)


@lru_cache(maxsize=65536)
def parse_price(raw):
    return old.src.p.cents(raw.decode())


def replay(job):
    root, key = job
    rel, pin, start, _ = old.src.SOURCES[key]
    path = root / Path(rel).name
    require(digest(path) == pin)
    by_product = defaultdict(list)
    start = date.fromisoformat(start)
    offsets = {
        (start + timedelta(days=i)).isoformat().encode(): i * 86400
        for i in range(-1, 200)
    }
    last = 0
    data = empty()
    with gzip.open(path, "rb") as src:
        require(next(src).rstrip() == old.src.p.HEADER.encode())
        for raw in src:
            data["rows"] += 1
            stamp, event, sku, rest = raw.split(b",", 3)
            if event not in TYPES:
                continue
            _, amount, user, _ = rest.rsplit(b",", 3)
            t = (
                offsets[stamp[:10]]
                + 3600 * int(stamp[11:13])
                + 60 * int(stamp[14:16])
                + int(stamp[17:19])
            )
            last = max(t, last)
            by_product[int(sku)].append(
                (t, TYPES[event], int(user), parse_price(amount))
            )
    for rows in by_product.values():
        measure(rows, last, data)
    return key, data


def collect(root, workers):
    with ProcessPoolExecutor(workers, mp_context=get_context("spawn")) as pool:
        parts = dict(pool.map(replay, [(root, k) for k in old.src.SOURCES]))
    return {
        "plan": digest(PLAN),
        "archives": {k: s[1] for k, s in old.src.SOURCES.items()},
        "parts": parts,
    }


def verify_group(group, n, changed):
    require(set(group) == {"drops", "pairs", "overlap", "by_second", "windows"})
    require(
        0 <= group["overlap"] <= group["drops"] <= min(group["pairs"], n)
        and group["overlap"] <= changed
    )
    require(set(group["by_second"]) == set(map(str, CUTS)))
    previous = Counter()
    codes = {"same", "dearer", "cheaper", "unknown"}
    for d in CUTS:
        c = Counter(group["by_second"][str(d)])
        require(not set(c) - codes - {"any", "edge", "intent", "purchase"})
        require(all(type(q) is int and q >= 0 for q in c.values()))
        require(0 <= c["purchase"] <= c["intent"] <= c["any"] <= group["pairs"])
        require(c["any"] == sum(c[k] for k in codes))
        require(c["edge"] <= c["any"] - previous["any"])
        require(all(previous[k] <= c[k] for k in codes | {"intent", "purchase"}))
        previous = c
    require(group["overlap"] <= previous["any"])
    require(set(group["windows"]) == set(MODES))
    for mode, raw in group["windows"].items():
        c = Counter(raw)
        require(all(type(v) is int and v >= 0 for v in raw.values()))
        allowed = {"starts", *map(str, CUTS)}
        if mode == "return":
            allowed.add("both_300_900")
            require(
                c["both_300_900"]
                <= min(group["windows"]["now"].get("300", 0), c["900"])
            )
            require(
                c["both_300_900"] + previous["purchase"]
                >= group["windows"]["now"].get("300", 0) + c["900"]
            )
        require(set(raw) <= allowed)
        require(
            c["starts"] == group["pairs"]
            if mode == "now"
            else c["starts"] <= previous["any"]
        )
        captured = [c[str(d)] for d in CUTS]
        require(
            captured == sorted(captured)
            and captured[-1] <= min(c["starts"], previous["purchase"])
        )


def verify(doc):
    old.require(digest(old.REPORT) == old.EXPECTED)
    ref = json.loads(old.REPORT.read_bytes())
    old.verify(ref)
    require(set(doc) == {"plan", "archives", "parts"})
    require(doc["plan"] == digest(PLAN))
    require(doc["archives"] == {k: v[1] for k, v in old.src.SOURCES.items()})
    require(set(doc["parts"]) == set(ref))
    for key, p in doc["parts"].items():
        previous = ref[key]["groups"]["main"]
        counts = Counter(previous["windows"]["3600"])
        require(set(p) == set(empty()))
        require(p["rows"] == ref[key]["total"]["rows"] and p["drops"] == previous["n"])
        require(p["follow"] == counts["seen"])
        delta = Counter(p["changed"])
        require(
            delta["n"] == counts["up"] + counts["down"]
            and delta["up"] == counts["up"]
            and delta["over"] == counts["over"]
        )
        require(delta["cents"] >= delta["up"] and (delta["up"] or not delta["cents"]))
        require(
            0
            <= delta["at_least_100"]
            <= delta["at_least_50"]
            <= delta["at_least_25"]
            <= delta["at_least_10"]
            <= delta["at_least_5"]
            <= delta["up"]
        )
        require(
            not set(delta)
            - {
                "cents",
                "up",
                "n",
                "over",
                *(f"at_least_{n}" for n in (5, 10, 25, 50, 100)),
            }
        )
        for name in COHORTS:
            verify_group(p[name], p["drops"], delta["n"])


def combine(doc, exclude=()):
    totals = empty()
    for key, p in doc["parts"].items():
        if key in exclude:
            continue
        for attr in ("rows", "drops", "follow"):
            totals[attr] += p[attr]
        totals["changed"].update(p["changed"])
        for name in COHORTS:
            for attr in ("drops", "pairs", "overlap"):
                totals[name][attr] += p[name][attr]
            for mode, c in p[name]["windows"].items():
                totals[name]["windows"][mode].update(c)
            for d, c in p[name]["by_second"].items():
                totals[name]["by_second"][d].update(c)
    return totals


def load():
    require(digest(REPORT) == PIN)
    doc = json.loads(REPORT.read_bytes())
    verify(doc)
    return doc


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--archives", type=Path)
    parser.add_argument("--workers", type=int, choices=range(1, 7), default=2)
    args = parser.parse_args()
    doc = load()
    if args.archives:
        fresh = collect(args.archives, args.workers)
        verify(fresh)
        require(fresh == doc)
    for exclude in ((), ("nov",)):
        r = combine(doc, exclude)
        print(
            "omitted",
            exclude,
            "rows",
            r["rows"],
            "drops",
            r["drops"],
            "later views",
            r["follow"],
            "first change",
            dict(r["changed"]),
        )
        for name in COHORTS:
            p = r[name]
            print(name, p["drops"], p["pairs"], p["overlap"])
            print(
                "both immediately 300s and return 900s",
                p["windows"]["return"]["both_300_900"],
            )
            for mode, c in p["windows"].items():
                print(mode, c["starts"], *(c[str(d)] for d in CUTS))
            print(
                "seconds any edge cart_or_purchase purchase same dearer cheaper unknown"
            )
            for d, c in p["by_second"].items():
                print(
                    d,
                    *(
                        c[k]
                        for k in (
                            "any",
                            "edge",
                            "intent",
                            "purchase",
                            "same",
                            "dearer",
                            "cheaper",
                            "unknown",
                        )
                    ),
                )


if __name__ == "__main__":
    main()
