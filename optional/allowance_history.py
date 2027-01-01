"""Offline coupon bounds on pinned completejourney and PriceCatcher records."""

import argparse
import csv
import json
from collections import Counter
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

from tools.sale_times import require, unique

from . import evening_retail as transactions
from . import still_history as archive
from .fold import digest

OUT = archive.ROOT / "results/allowance-history.json"
PLAN = archive.ROOT / "research/allowance-history-plan.ko.md"
PIN = "a17b8bcc316c5d4b7c198158b75f32bcecedc0c7a595e6249fe94125e961a3d7"
# threshold, flat charge, maximum discount, requested reduction, pre-discount shipping
BASE = (300, 100, 100, 10, False)
SALES = {
    "base": BASE,
    "threshold_200": (200, 100, 100, 10, False),
    "threshold_500": (500, 100, 100, 10, False),
    "maximum_50": (300, 100, 50, 10, False),
    "maximum_200": (300, 100, 200, 10, False),
    "cut_5": (300, 100, 100, 5, False),
    "cut_20": (300, 100, 100, 20, False),
    "before": (300, 100, 100, 10, True),
}
DAILY = {
    "base": (1000, 300, 100, 10, False),
    "before": (1000, 300, 100, 10, True),
    "cut_5": (1000, 300, 100, 5, False),
    "cut_20": (1000, 300, 100, 20, False),
    # Exploratory sensitivity: only the disclosed cap changes, not the watches.
    **{
        f"maximum_{cap}": (1000, 300, cap, 10, False)
        for cap in (50, 75, 125, 150, 200, 300)
    },
}
FIELDS = (
    "decisions",
    "unit",
    "strong",
    "tight",
    "fixed_strong",
    "fixed",
    "no_coupon",
    "cross",
    "worse",
    "interior",
    "endpoint_misses",
    "max_misses",
    "endpoint_lost_hits",
    "max_lost_hits",
)
SALES_FIELDS = (
    "oversize",
    "over_cap",
    "over_cap_hits",
    "unsafe_missed",
    "unsafe_strong_missed",
)
DAILY_FIELDS = (
    "watches",
    "missing",
    "observed",
    "silent",
    "stopped_days",
    "priced",
    "distinct",
    "first_equal",
    "never_seen",
    "cached_unit",
    "cached_strong",
    "cached_tight",
    "learn_strong",
    "learn_tight",
)


def shipping_limit(u, threshold, before=False):
    if u < threshold:
        return -1
    return u if before else u - threshold


def total(u, flat, limit, d):
    return u - d + (flat if d > limit else 0)


def floor(u, flat, limit, maximum):
    """Tight floor when all integer discounts from zero to maximum are possible."""
    require(all(type(x) is int for x in (u, flat, limit, maximum)))
    require(0 <= maximum <= u and -1 <= limit <= u and flat >= 0)
    end = total(u, flat, limit, maximum)
    if 0 <= limit < maximum:
        return min(u - limit, end)
    return end


def classify(u, d, budget, policy, n, counts):
    threshold, flat, cap, _, before = policy
    if d > u:
        counts["oversize"] += n
        return
    limit = shipping_limit(u, threshold, before)
    fee = flat if limit < 0 else 0
    base = u + fee
    maximum = min(cap, u)
    best = floor(u, flat, limit, maximum)
    known = total(u, flat, limit, d)
    truth = min(base, known) <= budget
    if d > maximum:
        counts["over_cap"] += n
        if truth:
            counts["over_cap_hits"] += n
            counts["unsafe_missed"] += n * (best > budget)
            counts["unsafe_strong_missed"] += n * (base - maximum > budget)
        return
    endpoint = total(u, flat, limit, maximum)
    require(base - maximum <= best <= min(known, base, endpoint))
    counts["decisions"] += n
    counts["unit"] += n * (u - maximum <= budget)
    counts["strong"] += n * (base - maximum <= budget)
    counts["tight"] += n * (best <= budget)
    counts["fixed_strong"] += n * (base - d <= budget)
    counts["fixed"] += n * truth
    counts["no_coupon"] += n * (base <= budget)
    counts["cross"] += n * (0 <= limit < maximum)
    counts["worse"] += n * (known > base)
    counts["interior"] += n * (best < min(base, endpoint))
    counts["endpoint_misses"] += n * (best <= budget < min(base, endpoint))
    counts["max_misses"] += n * (best <= budget < endpoint)
    counts["endpoint_lost_hits"] += n * (truth and min(base, endpoint) > budget)
    counts["max_lost_hits"] += n * (truth and endpoint > budget)
    return truth


def empty(extra):
    return Counter(dict.fromkeys(FIELDS + extra, 0))


def pairs():
    info = Counter(rows=0, single=0, positive=0, integral=0)
    grouped = {s: Counter() for s in ("first", "second")}
    july = datetime(2017, 7, 1, tzinfo=ZoneInfo("America/New_York")).timestamp()
    for _, _, qty, value, coupon, stamp in transactions.grocery_rows():
        info["rows"] += 1
        if qty != 1:
            continue
        info["single"] += 1
        if not (value > 0 and coupon > 0):
            continue
        info["positive"] += 1
        v, d = round(value * 100), round(coupon * 100)
        if v <= 0 or d <= 0 or max(abs(v - value * 100), abs(d - coupon * 100)) > 1e-6:
            continue
        info["integral"] += 1
        grouped["first" if stamp < july else "second"][v, d] += 1
    return info, grouped


def purchases(grouped, add, policy):
    counts = empty(SALES_FIELDS)
    threshold, flat, _, cut, _ = policy
    for (value, d), n in grouped.items():
        u = value + d if add else value
        budget = (u + (flat if u < threshold else 0)) * (100 - cut) // 100
        classify(u, d, budget, policy, n, counts)
    return counts


def paths(month):
    path = archive.GROCERY / f"pricecatcher_{month}.csv"
    archive.verify(path, archive.MONTHS[month])
    with path.open("rb") as f:
        next(f)
        start = archive.run_start({int(row[8:10]) for row in f})
    tracks = {}
    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = csv.reader(f, strict=True)
        require(next(rows) == ["date", "premise_code", "item_code", "price"])
        previous = -1
        for date, shop, sku, raw in rows:
            tick = int(date[8:]) - start
            if not 0 <= tick < 15:
                continue
            require(date[:7] == month and tick >= previous)
            previous = tick
            key = (shop, sku)
            if tick == 0:
                require(key not in tracks)
                tracks[key] = [None] * 15
            if key in tracks:
                value = Decimal(raw) * 100
                require(value == int(value) > 0 and tracks[key][tick] is None)
                tracks[key][tick] = int(value)
    # A lower cost case for a shared public fee rule per store, never private quotes.
    threshold, _, cap, _, _ = DAILY["base"]
    stores = {"band": set(), "rest": set()}
    for (shop, _), path in tracks.items():
        stores["band" if threshold <= path[0] < threshold + cap else "rest"].add(shop)
    sizes = {k: len(v) for k, v in stores.items()}
    sizes["all"] = len(stores["band"] | stores["rest"])
    return start, Counter(tuple(v) for v in tracks.values()), sizes


def replay(tracks, policy, bandwidth=None):
    groups = {g: empty(DAILY_FIELDS) for g in ("band", "rest")}
    threshold, flat, cap, cut, _ = policy
    if bandwidth is None:
        bandwidth = cap
    for path, n in tracks.items():
        start = path[0]
        counts = groups[
            "band" if threshold <= start < threshold + bandwidth else "rest"
        ]
        counts["watches"] += n
        budget = (start + (flat if start < threshold else 0)) * (100 - cut) // 100
        last = None
        prices = set()
        learned = set()
        hit = False
        for t, u in enumerate(path[1:], 1):
            if u is None:
                counts["missing"] += n
                continue
            counts["observed"] += n
            if u == last:
                counts["silent"] += n
                continue
            if last is None:
                counts["priced"] += n
                counts["first_equal"] += n * (start == u)
            last = u
            # Separate post hoc controls: cache previously rejected identical
            # prices, or get a binding rule for every later price at first quote.
            signals = {k: counts[k] for k in ("unit", "strong", "tight")}
            qualifies = classify(u, min(u, 50), budget, policy, n, counts)
            for k, old in signals.items():
                if counts[k] > old:
                    if u not in prices:
                        counts["cached_" + k] += n
                    if k != "unit" and (k not in learned or qualifies):
                        counts["learn_" + k] += n
                        learned.add(k)
            prices.add(u)
            if qualifies:
                hit = True
                counts["stopped_days"] += (len(path) - t - 1) * n
                break
        counts["never_seen"] += n * (last is None)
        counts["distinct"] += n * len(prices)
        # Independently scan all observations for the first possible acceptance.
        first = next(
            (
                i
                for i, p in enumerate(path[1:], 1)
                if p is not None
                and min(
                    p + (flat if p < threshold else 0),
                    max(0, p - 50)
                    + (
                        flat if (p if policy[-1] else max(0, p - 50)) < threshold else 0
                    ),
                )
                <= budget
            ),
            None,
        )
        require((t if hit else None) == first)
    combined = groups["band"].copy()
    combined.update(groups["rest"])
    return {"all": combined, **groups}


def sources():
    return {
        "files": {
            p.name: digest(p)
            for p in (PLAN, Path(archive.__file__), Path(transactions.__file__))
        },
        "transactions": transactions.DIGESTS["grocery"],
        "months": {m: archive.MONTHS[m] for m in archive.HOLDOUT},
    }


def gather():
    info, grouped = pairs()
    sales = {}
    for half, rows in grouped.items():
        sales[half] = {
            mode: {k: purchases(rows, mode == "add", p) for k, p in SALES.items()}
            for mode in ("value", "add")
        }
    history = {}
    for month in archive.HOLDOUT:
        start, tracks, stores = paths(month)
        history[month] = {
            "start": start,
            "stores": stores,
            "cases": {k: replay(tracks, p, DAILY["base"][2]) for k, p in DAILY.items()},
        }
    return {"sources": sources(), "sample": info, "sales": sales, "history": history}


def rules(c, pre=False):
    require(all(type(v) is int and v >= 0 for v in c.values()))
    require(
        c["no_coupon"]
        <= c["fixed"]
        <= c["tight"]
        <= c["strong"]
        <= c["unit"]
        <= c["decisions"]
    )
    require(c["fixed"] <= c["fixed_strong"] <= c["strong"])
    require(c["endpoint_misses"] <= c["interior"] <= c["cross"] <= c["decisions"])
    require(c["endpoint_misses"] <= c["max_misses"] <= c["tight"])
    require(c["strong"] - c["tight"] <= c["cross"])
    require(c["endpoint_lost_hits"] <= c["max_lost_hits"] <= c["fixed"])
    require(
        c["endpoint_lost_hits"] <= c["endpoint_misses"]
        and c["max_lost_hits"] <= c["max_misses"]
    )
    if pre:
        require(c["cross"] == 0 and c["fixed"] == c["fixed_strong"])


def check(data):
    require(data["sources"] == sources())
    sample = data["sample"]
    require(
        sample["rows"] == 1469307
        and sample["integral"]
        <= sample["positive"]
        <= sample["single"]
        <= sample["rows"]
    )
    require(tuple(data["sales"]) == ("first", "second"))
    lines = 0
    for half in data["sales"].values():
        sizes = set()
        for mode in ("value", "add"):
            require(tuple(half[mode]) == tuple(SALES))
            for name, c in half[mode].items():
                require(c.keys() == empty(SALES_FIELDS).keys())
                rules(c, name == "before")
                require(
                    c["unsafe_strong_missed"]
                    <= c["unsafe_missed"]
                    <= c["over_cap_hits"]
                    <= c["over_cap"]
                )
                require(mode != "add" or not c["oversize"])
                sizes.add(c["decisions"] + c["oversize"] + c["over_cap"])
        require(len(sizes) == 1)
        lines += sizes.pop()
    require(lines == sample["integral"])
    require(tuple(data["history"]) == archive.HOLDOUT)
    for d in data["history"].values():
        require(tuple(d["cases"]) == tuple(DAILY))
        sizes = d["stores"]
        require(
            max(sizes["rest"], sizes["band"])
            <= sizes["all"]
            <= sizes["rest"] + sizes["band"]
        )
        for name, groups in d["cases"].items():
            if name.startswith("maximum_"):
                for g, c in groups.items():
                    anchor = d["cases"]["base"][g]
                    for k in (
                        "watches",
                        "decisions",
                        "fixed",
                        "fixed_strong",
                        "missing",
                        "observed",
                        "no_coupon",
                    ):
                        require(c[k] == anchor[k])
            for c in groups.values():
                require(c.keys() == empty(DAILY_FIELDS).keys())
                rules(c, name == "before")
                require(
                    c["fixed"]
                    <= c["cached_tight"]
                    <= c["cached_strong"]
                    <= c["cached_unit"]
                    <= c["distinct"]
                )
                require(c["learn_tight"] <= c["learn_strong"])
                for k in ("strong", "tight"):
                    require(c["fixed"] <= c["learn_" + k] <= c["cached_" + k] <= c[k])
                require(c["watches"] == c["never_seen"] + c["priced"])
                require(
                    c["watches"] * 14
                    == c["observed"] + c["missing"] + c["stopped_days"]
                )
                require(c["observed"] == c["silent"] + c["decisions"])
                require(c["fixed"] <= c["priced"] <= c["distinct"] <= c["decisions"])
            require(
                all(
                    groups["all"][k] == groups["band"][k] + groups["rest"][k]
                    for k in groups["all"]
                )
            )


def load():
    require(digest(OUT) == PIN)
    data = json.loads(OUT.read_text(), object_pairs_hook=unique)
    check(data)
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    data = load()
    if args.replay:
        require(data == gather())
    print(data["sample"])
    print("month cohort watches decisions unit strong tight fixed_strong fixed")
    for month, d in data["history"].items():
        for group, c in d["cases"]["base"].items():
            print(
                month,
                group,
                *[
                    c[k]
                    for k in (
                        "watches",
                        "decisions",
                        "unit",
                        "strong",
                        "tight",
                        "fixed_strong",
                        "fixed",
                    )
                ],
            )


if __name__ == "__main__":
    main()
