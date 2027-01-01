"""PriceCatcher Q4 replay. All watches are synthetic. No merchant calls or downloads."""

import argparse
import hashlib
import json
import random
from array import array
from bisect import bisect_left
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "artifacts/prices-grocery"
PLAN = ROOT / "research/catch-renew-crossing-cost-plan.ko.md"
RESULT = ROOT / "results/measured/catch-renew-crossing-cost.json"
PLAN_HASH = "41979e826c44932ec9051ab283f7e950d2e054b8f1af3e186f6d45e63bce02aa"
RESULT_HASH = "2464edf345d2490253bcfe9bf505132164eaff7166e8f069053d500ef40e702a"
FIRST = date(2024, 10, 1)
DAYS, WINDOWS = 92, 13
COHORTS = ("sparse", "one", "eight", "sixty_four", "sparse_new", "eight_new")
FEATURES = (
    "agents",
    "keys",
    "repeat",
    "repeat_hits",
    "repeat_agents",
    "limited",
    "limited_hits",
    "limited_agents",
    "active_windows",
    "repeat_over",
    "limited_over",
    "merged_saves",
)
METHODS = ("independent", "merged", "all", "possible", "repeat", "limited")


def need(ok):
    if not ok:
        raise ValueError("inconsistent cost replay")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def cents(raw):
    major, _, minor = raw.partition(b".")
    need(
        major.isdigit() and (not minor or minor.isdigit()) and not minor[2:].strip(b"0")
    )
    return 100 * int(major) + int(minor[:2].ljust(2, b"0"))


def read(cache, year=2024):
    """Leave missing days empty. Conflicting duplicates remove the whole pair."""
    first = FIRST.replace(year=year)
    dates = {(first + timedelta(days=i)).isoformat().encode(): i for i in range(DAYS)}
    sources, panel, memo, bad = [], {}, {}, set()
    day_totals = [0] * DAYS
    for month in ("10", "11", "12"):
        path = cache / f"pricecatcher_{year}-{month}.csv"
        key = month.encode()
        rows = duplicates = conflicts = 0
        raw = path.read_bytes()
        lines = raw.splitlines()
        need(lines[0] == b"date,premise_code,item_code,price")
        for line in lines[1:]:
            day, place, sku, quote = line.split(b",")
            need(day[5:7] == key and place.isdigit() and sku.isdigit())
            at = dates[day]
            day_totals[at] += 1
            rows += 1
            shop, item = int(place), int(sku)
            if quote not in memo:
                memo[quote] = cents(quote)
            price = memo[quote]
            if shop not in panel:
                panel[shop] = {}
            store = panel[shop]
            if item not in store:
                store[item] = array("i", [-1]) * DAYS
            prev = store[item][at]
            if prev >= 0:
                if price == prev:
                    duplicates += 1
                else:
                    conflicts += 1
                    bad.add((shop, item))
            store[item][at] = price
        sources.append(
            {
                "file": path.name,
                "sha256": hashlib.sha256(raw).hexdigest(),
                "rows": rows,
                "duplicates": duplicates,
                "conflicts": conflicts,
            }
        )
        del raw, lines
    for shop, item in bad:
        del panel[shop][item]
    panel = {k: v for k, v in panel.items() if v}
    return panel, {
        "sources": sources,
        "daily_rows": day_totals,
        "excluded_pairs": len(bad),
        "pairs": sum(map(len, panel.values())),
        "shops": len(panel),
    }


def profile(shop, item, period, n):
    """Same price series and pre-drawn limits across all policies."""
    rng = random.Random(f"crossing-cost/{shop}/{item}/{period}")
    active = rng.randrange(64) == 0
    ratios = [rng.randrange(80, 121) for _ in range(n)]
    return active, ratios[0], sorted(ratios[:8]), sorted(ratios)


def demand(a, h, z, stable, new):
    """Count limits b=floor(a*rate/100) satisfying z <= b < h."""
    if a == 0:
        n = int(z == 0 < h)
        return (n * stable[0], n, 8 * n, 64 * n, n * new[0], 8 * n)
    low, high = (z * 100 + a - 1) // a, (h * 100 + a - 1) // a

    def many(ordered):
        return bisect_left(ordered, high) - bisect_left(ordered, low)

    one = int(low <= stable[1] < high)
    return (
        one * stable[0],
        one,
        many(stable[2]),
        many(stable[3]),
        int(new[0] and low <= new[1] < high),
        many(new[2]),
    )


def windows(shop, products):
    """Each entry contains all pairs and a subset where a prior decline is possible."""
    periods = [[[0, {}] for _ in range(WINDOWS)] for _ in range(2)]
    for item, quotes in sorted(products.items()):
        stable = None
        for t in range(WINDOWS):
            pos = t * 7
            seq = [x for x in quotes[pos : pos + 8] if x >= 0]
            if len(seq) < 2:
                continue
            observed = periods[0][t]
            exact = periods[1][t] if quotes[pos] >= 0 and quotes[pos + 7] >= 0 else None
            observed[0] += 1
            if exact is not None:
                exact[0] += 1
            peak = max(seq[:-1])
            if peak <= seq[-1]:
                continue
            if stable is None:
                stable = profile(shop, item, "stable", 64)
            hits = demand(seq[0], peak, seq[-1], stable, profile(shop, item, t, 8))
            observed[1][item] = hits
            if exact is not None:
                exact[1][item] = hits
    return periods


def fold(periods):
    """Prefix guarantee is per premise, with no pooling across unrelated stores."""
    known = [set() for _ in COHORTS]
    paid = [0] * len(COHORTS)
    wasted = [0] * len(COHORTS)
    for total, possible in periods:
        data = []
        for i in range(len(COHORTS)):
            # Only past keys, current public eligibility and prior spend are visible here.
            repeat = sorted(known[i].intersection(possible))
            credit = paid[i] // 10 - wasted[i]
            need(credit >= 0)
            limited = repeat[:credit]
            active = {k: v[i] for k, v in possible.items() if v[i] > 0}
            n = len(active)
            requests = sum(active.values())
            r = sum(k in active for k in repeat)
            l = sum(k in active for k in limited)
            wasted[i] += len(limited) - l
            need(10 * wasted[i] <= paid[i])
            paid[i] += n
            known[i] = set(active)
            data.append(
                (
                    requests,
                    n,
                    len(repeat),
                    r,
                    sum(active.get(k, 0) for k in repeat),
                    len(limited),
                    l,
                    sum(active.get(k, 0) for k in limited),
                    int(n > 0),
                    int(len(repeat) > r),
                    int(len(limited) > l),
                    int(requests > n),
                )
            )
        yield total, len(possible), data


def allocate():
    return [[0, 0, 0, [[0] * len(FEATURES) for _ in COHORTS]] for _ in range(WINDOWS)]


def add(dest, periods):
    for acc, (total, eligible, groups) in zip(dest, fold(periods), strict=True):
        if not total:
            continue
        acc[0] += total
        acc[1] += eligible
        acc[2] += 1
        for row, g in zip(acc[3], groups, strict=True):
            for j, n in enumerate(g):
                row[j] += n


def describe(index, acc):
    total, possible, shops, stats = acc
    return {
        "week": index + 1,
        "pairs": total,
        "possible": possible,
        "shop_windows": shops,
        "cohorts": {
            k: dict(zip(FEATURES, r, strict=True))
            for k, r in zip(COHORTS, stats, strict=True)
        },
    }


def combine(rows):
    adjusted = {
        "pairs": sum(x["pairs"] for x in rows),
        "possible": sum(x["possible"] for x in rows),
        "shop_windows": sum(x["shop_windows"] for x in rows),
        "cohorts": {},
    }
    for k in COHORTS:
        adjusted["cohorts"][k] = {
            f: sum(x["cohorts"][k][f] for x in rows) for f in FEATURES
        }
    return adjusted


def policies(table, key):
    d = table["cohorts"][key]
    n, agents = d["keys"], d["agents"]

    def summary(checks, pre, hits, covered):
        return {
            "checks": checks,
            "pre": pre,
            "used": hits,
            "waste": pre - hits,
            "warm_agents": covered,
        }

    return {
        "independent": summary(agents, 0, 0, 0),
        "merged": summary(n, 0, 0, 0),
        "all": summary(table["pairs"], table["pairs"], n, agents),
        "possible": summary(table["possible"], table["possible"], n, agents),
        **{
            k: summary(
                n + d[k] - d[k + "_hits"], d[k], d[k + "_hits"], d[k + "_agents"]
            )
            for k in ("repeat", "limited")
        },
    }


def replay(cache=CACHE):
    panel, info = read(cache)
    tables = [allocate(), allocate()]
    for shop, items in panel.items():
        for acc, events in zip(tables, windows(shop, items), strict=True):
            add(acc, events)
    strata = {}
    for name, table in zip(("observed", "exact"), tables, strict=True):
        weeks = [describe(i, a) for i, a in enumerate(table)]
        totals = combine(weeks)
        strata[name] = {
            "weeks": weeks,
            "total": totals,
            "policies": {k: policies(totals, k) for k in COHORTS},
        }
    return {"info": info, "strata": strata}


def validate(doc):
    info = doc["info"]
    need(sum(info["daily_rows"]) == sum(r["rows"] for r in info["sources"]))
    need(len(info["daily_rows"]) == DAYS and len(info["sources"]) == 3)
    need(sorted(doc["strata"]) == ["exact", "observed"])
    for data in doc["strata"].values():
        weeks = data["weeks"]
        need(len(weeks) == WINDOWS and data["total"] == combine(weeks))
        for i, w in enumerate(weeks):
            need(i + 1 == w["week"] and 0 <= w["shop_windows"] <= w["pairs"])
            for k, d in w["cohorts"].items():
                need(
                    k in COHORTS
                    and set(d) == set(FEATURES)
                    and all(type(v) is int and v >= 0 for v in d.values())
                )
                need(d["keys"] <= w["possible"] <= w["pairs"])
                need(d["keys"] <= d["agents"] <= d["keys"] * 64)
                need(d["limited"] <= d["repeat"] <= w["possible"])
                need(
                    d["limited_hits"] <= d["repeat_hits"] <= min(d["repeat"], d["keys"])
                )
                need(d["limited_agents"] <= d["repeat_agents"] <= d["agents"])
                need(d["limited_hits"] <= min(d["limited"], d["limited_agents"]))
                need(d["repeat_hits"] <= d["repeat_agents"])
                need(d["merged_saves"] <= d["active_windows"] <= w["shop_windows"])
                need(d["limited_over"] <= d["repeat_over"] <= w["shop_windows"])
        for k in COHORTS:
            need(data["policies"][k] == policies(data["total"], k))
            paid = waste = 0
            for i, w in enumerate(weeks):
                d = w["cohorts"][k]
                if i == 0:
                    need(d["repeat"] == 0)
                waste += d["limited"] - d["limited_hits"]
                need(waste * 10 <= paid)
                paid += d["keys"]
            p = data["policies"][k]
            need(all(p[m]["checks"] >= paid for m in METHODS))
            need(
                p["limited"]["checks"]
                <= p["repeat"]["checks"]
                <= p["possible"]["checks"]
                <= p["all"]["checks"]
            )
    for x, y in zip(
        doc["strata"]["observed"]["weeks"], doc["strata"]["exact"]["weeks"], strict=True
    ):
        need(y["pairs"] <= x["pairs"] and y["possible"] <= x["possible"])
    return doc


def verified():
    need(digest(PLAN) == PLAN_HASH and digest(RESULT) == RESULT_HASH)
    return validate(json.loads(RESULT.read_bytes()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    parser.add_argument("--cache", type=Path, default=CACHE)
    args = parser.parse_args()
    result = verified()
    if args.replay:
        need(result == replay(args.cache))
    print(sum(r["rows"] for r in result["info"]["sources"]), result["info"]["pairs"])
    for c, p in result["strata"]["observed"]["policies"].items():
        print(c, *(p[m]["checks"] for m in METHODS), p["limited"]["warm_agents"])
