"""Replay two local public price panels. Count policy handoffs, never model outputs."""

import argparse
import csv
import io
import json
import re
from collections import Counter, defaultdict
from zipfile import ZipFile

from optional import grocery

REPORT = grocery.REPORT.with_name("skill-history.json")
DAYS = (1, 3, 7, 14)
DROPS = (5, 10, 20)
# Input grid positions of enrolments. Every 15 days with 14 full follow-up days.
FRESH = (0, 15)
ONLINE = (0, 60, 120, 180, 240)
PLANS = {
    "fresh_daily": (FRESH, 1),
    "appliance_daily": (ONLINE, 1),
    "appliance_6h": (ONLINE, 4),
}


def source_info():
    previous = json.loads(grocery.REPORT.read_bytes())
    fresh = previous["fresh_daily"]
    online = previous["appliances_six_hourly"]
    return {
        "fresh_sha256": fresh["file_sha256"],
        "codes_sha256": fresh["fresh_codes_sha256"],
        "online_sha256": online["price_tables_sha256"],
        "fresh_positive": fresh["observations"]["positive"],
        "online_positive": online["observations"]["positive"],
    }


def fresh_prices():
    info = source_info()
    if grocery.digest(grocery.MALAYSIA.read_bytes()) != info["fresh_sha256"]:
        raise ValueError("Unexpected PriceCatcher archive")
    with (grocery.SOURCES / "lookup_item.csv").open(encoding="utf-8-sig") as f:
        items = {
            r["item_code"]
            for r in csv.DictReader(f)
            if r["item_group"] == "BARANGAN SEGAR"
        }
    if grocery.digest("\n".join(sorted(items)).encode()) != info["codes_sha256"]:
        raise ValueError("Different set of fresh products")
    slots = [defaultdict(dict) for _ in range(31)]
    counts = Counter()
    with grocery.MALAYSIA.open(encoding="utf-8-sig") as f:
        rows = csv.reader(f)
        if next(rows) != ["date", "premise_code", "item_code", "price"]:
            raise ValueError("Unexpected PriceCatcher columns")
        for day, site, item, price in rows:
            if item in items:
                grocery.record(
                    slots[int(day[-2:]) - 1], int(item), int(site), price, counts
                )
    return slots


def online_prices():
    slots = [defaultdict(dict) for _ in range(324)]
    counts = Counter()
    hashes = []
    with ZipFile(grocery.ONLINE) as archive:
        names = sorted(
            n for n in archive.namelist() if re.fullmatch("prices/[0-9]+[.]csv", n)
        )
        if len(names) != 30 or len(set(names)) != 30:
            raise ValueError("Unexpected number of price tables")
        for item, name in enumerate(names):
            if archive.getinfo(name).file_size > 2 * 2**20:
                raise ValueError("Unexpected table size")
            data = archive.read(name)
            hashes.append(grocery.digest(data))
            rows = csv.reader(io.StringIO(data.decode()), delimiter=";")
            sites = list(map(int, next(rows)[1:]))
            for slot, row in zip(slots, rows, strict=True):
                for site, price in zip(sites, row[1:], strict=True):
                    grocery.record(slot, item, site, price.strip(), counts)
    if grocery.digest("\n".join(hashes).encode()) != source_info()["online_sha256"]:
        raise ValueError("Unexpected appliance archive")
    return slots


def trace(prices, drop, step):
    """Starting quote first. Stop after the first positive qualifying observation."""
    base = previous = prices[0]
    if base <= 0 or not 0 < drop < 100 or step <= 0:
        raise ValueError("Expected a positive starting price and valid threshold")
    changed = cuts = missing = 0
    for tick, price in enumerate(prices[step::step], start=1):
        if price:
            changed += price != previous
            cuts += price < previous
            previous = price
            if price * 100 <= base * (100 - drop):
                return tick, missing, changed, cuts, True
        else:
            missing += 1
    return (len(prices) - 1) // step, missing, changed, cuts, False


def row(limit):
    return {
        "enrolled": 0,
        "checks": 0,
        "missing": 0,
        "known": 0,
        "changed": 0,
        "cuts": 0,
        "candidates": 0,
        "silent_incomplete": 0,
        "no_followup_price": 0,
        "known_nonmatches": [0] * (limit + 1),
        "prior_known_on_hit": [0] * limit,
        "hit_at_tick": [0] * limit,
    }


def tally(target, outcome):
    tick, missing, changes, cuts, hit = outcome
    known = tick - missing
    target["enrolled"] += 1
    target["checks"] += tick
    target["missing"] += missing
    target["known"] += known
    target["changed"] += changes
    target["cuts"] += cuts
    target["candidates"] += hit
    target["silent_incomplete"] += not hit and missing > 0
    target["no_followup_price"] += known == 0
    target["known_nonmatches"][known - hit] += 1
    if hit:
        target["prior_known_on_hit"][known - 1] += 1
        target["hit_at_tick"][tick - 1] += 1


def metrics(counts):
    def ratio(total, n):
        return round(total / n, 6) if n else None

    def percentile(hist, p):
        total = sum(hist)
        if not total:
            return None
        cumulative = 0
        for i, count in enumerate(hist):
            cumulative += count
            if 100 * cumulative >= p * total:
                return i
        raise ValueError("Unexpected histogram")

    hits = counts["candidates"]
    prior = counts["prior_known_on_hit"]
    return {
        "known_nonmatches_per_enrollment": ratio(
            counts["known"] - hits, counts["enrolled"]
        ),
        "known_nonmatches_per_observable": ratio(
            counts["known"] - hits, counts["enrolled"] - counts["no_followup_price"]
        ),
        "prior_known_per_hit": ratio(sum(i * n for i, n in enumerate(prior)), hits),
        "prior_known_per_hit_median": percentile(prior, 50),
        "prior_known_per_hit_p90": percentile(prior, 90),
        "handoffs_avoided_vs_cuts": counts["cuts"] - hits,
        "handoffs_avoided_vs_first_candidate": 0,
    }


def panel(slots, starts, ticks_per_day, step):
    if ticks_per_day % step:
        raise ValueError("Checks must align with each day")
    totals = {
        f"d{day}.p{drop}": row(day * ticks_per_day // step)
        for day in DAYS
        for drop in DROPS
    }
    for start in starts:
        last = start + ticks_per_day * max(DAYS)
        if last >= len(slots):
            raise ValueError("Incomplete window")
        observations = slots[start : last + 1]
        for item, sites in observations[0].items():
            for site, price in sites.items():
                if not price:
                    continue
                series = [day.get(item, {}).get(site, 0) for day in observations]
                for day in DAYS:
                    history = series[: day * ticks_per_day + 1]
                    for drop in DROPS:
                        tally(totals[f"d{day}.p{drop}"], trace(history, drop, step))
    for counts in totals.values():
        counts["metrics"] = metrics(counts)
    return totals


def generate():
    info = source_info()
    fresh = fresh_prices()
    online = online_prices()
    for slots, key in [(fresh, "fresh_positive"), (online, "online_positive")]:
        if sum(len(grocery.positive(slot)) for slot in slots) != info[key]:
            raise ValueError("Source totals changed")
    return {
        "source": info,
        "panels": {
            "fresh_daily": panel(fresh, FRESH, 1, 1),
            "appliance_daily": panel(online, ONLINE, 4, 4),
            "appliance_6h": panel(online, ONLINE, 4, 1),
        },
    }


def verify(report):
    panels = report["panels"]
    if report["source"] != source_info() or panels.keys() != PLANS.keys():
        raise ValueError("Unexpected data source")
    for name, (_, cadence) in PLANS.items():
        rows = panels[name]
        if set(rows) != {f"d{d}.p{p}" for d in DAYS for p in DROPS}:
            raise ValueError("Unexpected comparison cells")
        count = rows["d1.p5"]["enrolled"]
        for day in DAYS:
            for drop in DROPS:
                r = rows[f"d{day}.p{drop}"]
                limit = day * cadence
                n = r["candidates"]
                known = r["known"]
                hit = r["hit_at_tick"]
                prior = r["prior_known_on_hit"]
                miss = r["known_nonmatches"]
                if not (
                    r["enrolled"] == count > 0
                    and 0 <= n <= r["cuts"] <= r["changed"] <= known <= r["checks"]
                    and 0
                    <= r["no_followup_price"]
                    <= r["silent_incomplete"]
                    <= count - n
                    and known + r["missing"] == r["checks"]
                    and len(hit) == len(prior) == limit
                    and len(miss) == limit + 1
                    and all(type(v) is int and v >= 0 for v in hit + prior + miss)
                    and sum(miss) == count
                    and sum(hit) == sum(prior) == n
                    and sum(i * v for i, v in enumerate(miss)) == known - n
                    and sum(i * v for i, v in enumerate(hit, 1)) + (count - n) * limit
                    == r["checks"]
                    and all(a <= b for a, b in zip(prior, miss))
                    and miss[0] == prior[0] + r["no_followup_price"]
                    and miss[-1] + r["silent_incomplete"] + n == count
                    and r["metrics"] == metrics(r)
                ):
                    raise ValueError("Inconsistent watch counts")
            stricter = [rows[f"d{day}.p{drop}"]["candidates"] for drop in DROPS]
            if stricter != sorted(stricter, reverse=True):
                raise ValueError("Stricter thresholds cannot create more matches")
        for drop in DROPS:
            hits = [rows[f"d{d}.p{drop}"]["candidates"] for d in DAYS]
            if hits != sorted(hits):
                raise ValueError("Additional time cannot remove a first match")
    for key, daily in panels["appliance_daily"].items():
        dense = panels["appliance_6h"][key]
        if (
            daily["enrolled"] != dense["enrolled"]
            or daily["candidates"] > dense["candidates"]
        ):
            raise ValueError("Hourly subsets lost a daily observation")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--save", action="store_true")
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    result = json.loads(REPORT.read_bytes()) if args.check else generate()
    verify(result)
    if args.save:
        REPORT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    elif args.replay and result != json.loads(REPORT.read_bytes()):
        raise SystemExit("Changed public history")
    print("Two archived sources, 36 price watch conditions")


if __name__ == "__main__":
    main()
