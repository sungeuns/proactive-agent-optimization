"""Cost and observable reentry across matched French fuel and Malaysian grocery panels."""

import argparse
import gzip
import json
from bisect import bisect_right
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
from itertools import chain
from multiprocessing import get_context
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile

from . import catch_renew_crossing_cost as grocery
from . import catch_renew_postmark_data as fuel

ROOT = grocery.ROOT
OUT = ROOT / "results/measured/catch-renew-resume-data.json"
PLAN = ROOT / "research/catch-renew-resume-data-plan.ko.md"
PIN = "ac5add0974b163ff38f18c4bae069d0db1133efbc5d7f620bad2709c1e000849"
MONTHS = ("01", "07")
FOOD = tuple(f"{y}-{m}" for y in (2024, 2025, 2026) for m in MONTHS)
FUEL = ("2022", "2023", "2024", "2025")
HOURS = (24, 72, 168, 336)
PERIODS = {"food": HOURS, "fuel": (1, 6, *HOURS)}
POLICY = ("full", "history", "final", "peak", "both")
DAY = fuel.DAY
SIZE = 64
OVERHEAD = 192


def check(ok):
    if not ok:
        raise ValueError("Invalid resume data replay")


def sha(x):
    return sha256(x).hexdigest()


def encode(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()


def sources():
    file = Path(__file__).read_bytes()
    token = f'PIN = "{PIN}"'.encode()
    check(file.count(token) == 1)
    return {
        "plan": sha(PLAN.read_bytes()),
        "script": sha(file.replace(token, b'PIN = ""')),
        "parsers": {
            m.__name__: sha(Path(m.__file__).read_bytes())
            for m in (fuel, fuel.fuel, fuel.fuel.station, grocery)
        },
        "food": {
            "source": "Malaysia KPDN and DOSM, PriceCatcher",
            "url": "https://data.gov.my/data-catalogue/pricecatcher",
            "license": "https://creativecommons.org/licenses/by/4.0/",
            "changes": "Converted prices to sen and grouped item paths by store. January and July 2024–2026.",
        },
        "fuel": fuel.sources()["credit"]
        | {
            "changes": "Diesel quotes, interruptions and closures grouped by postal prefix for January and July. Simulated watch budgets and reconnects."
        },
        "periodHours": {s: list(v) for s, v in PERIODS.items()},
        "panel": SIZE,
        "overheadBytes": OVERHEAD,
    }


def choose(items, size=SIZE):
    candidates = sorted(
        ((-n, k, path) for k, (n, path) in items.items() if n and path[0][1] > 0)
    )
    return [p for _, _, p in candidates[:size]] if len(candidates) >= size else []


def body(rows):
    raw = encode(rows)
    return len(raw), len(gzip.compress(raw, compresslevel=6, mtime=0))


def observe(paths, seconds):
    """Zero = unknown or stopped. Never promote a missing quote to an over-budget price."""
    counts = Counter(
        dict.fromkeys(
            [
                "extra",
                *(
                    f"{key}{rate}"
                    for key in (
                        "eligible",
                        "target",
                        "direct",
                        "complete",
                        "same",
                        "continuous",
                    )
                    for rate in (95, 100)
                ),
            ],
            0,
        )
    )
    full = []
    history = []
    final = []
    peak = []
    both = []
    for code, path in enumerate(paths):
        check(path and path[0][0] == 0 and path[0][1] > 0)
        old = current = high = tail = path[0][1]
        missing = False
        start = len(history)
        previous = 0
        for t, value in path[1:]:
            if t > seconds:
                break
            check(t > previous and value >= 0)
            previous = t
            if current != value:
                history.append([t, code, value])
            current = value
            high = max(high, current)
            missing |= not current
            tail = max(tail, current) if current else 0
        full.append([code, current])
        if old != current:
            final.append([code, current])
        if high > max(old, current):
            peak.append([code, current, high])
            counts["extra"] += 1
        elif old != current:
            peak.append([code, current])
        if missing and current:
            both.append([code, current, high, tail])
        elif old != current or high > max(old, current):
            both.append(peak[-1])
        counts["withGap"] += missing
        counts["absent"] += not current
        counts["returned"] += missing and current > 0
        counts["churn"] += len(history) > start and old == current
        counts["unseenChange"] += len(history) > start and old == current and high > old
        # Recreate public evidence using only the endpoint and an optional high.
        proof = peak[-1] if peak and peak[-1][0] == code else [code, old]
        check(proof[1] == current)
        dual = both[-1] if both and both[-1][0] == code else [code, old]
        check(dual[1] == current)
        for rate in (95, 100):
            limit = old * rate // 100
            if not 0 < current <= limit:
                continue
            counts[f"eligible{rate}"] += 1
            truth = old > limit or any(v > limit for _, _, v in history[start:])
            check(truth == (max([old, *proof[2:]]) > limit))
            contiguous = old > limit
            for _, _, v in history[start:]:
                contiguous = (contiguous or v > limit) if v else False
            check(contiguous == (dual[3] > limit if len(dual) == 4 else truth))
            counts[f"continuous{rate}"] += contiguous
            if truth:
                counts[f"target{rate}"] += 1
                counts[f"direct{rate}"] += old > limit
                counts[f"complete{rate}"] += not missing
                counts[f"same{rate}"] += old == current
    history.sort()
    counts["panels"] = 1
    counts["noChanges"] = int(not history)
    counts["live"] = int(bool(final))
    sizes = {}
    for policy, rows in zip(POLICY, (full, history, final, peak, both), strict=True):
        raw, size = body(rows)
        sizes[policy] = size
        counts[policy + "Rows"] = len(rows)
        counts[policy + "Json"] = raw
        counts[policy + "Gzip"] = size
        counts[policy + "Cost"] = size + OVERHEAD
    counts["historyLarger"] = sizes["history"] > sizes["full"]
    counts["peakLarger"] = sizes["peak"] > sizes["full"]
    counts["peakWins"] = sizes["peak"] < sizes["history"]
    counts["adaptive"] = min(sizes["peak"], sizes["history"]) + OVERHEAD
    return Counter({k: int(v) for k, v in counts.items()})


def summarize(boards, periods, size=SIZE):
    totals = {str(h): Counter() for h in periods}
    for values in boards.values():
        paths = choose(values, size)
        if paths:
            for h in periods:
                totals[str(h)].update(observe(paths, 3600 * h))
    return {"offered": len(boards), "cases": totals}


def foods(path, period):
    boards = defaultdict(dict)
    slots = {}
    memo = {}
    rows = conflict = duplicates = 0
    seen = set()
    last = 0
    stamp = period.encode()
    with path.open("rb") as f:
        check(next(f).strip() == b"date,premise_code,item_code,price")
        for line in f:
            date, shop, item, value = line.rstrip().split(b",")
            day = int(date[-2:])
            check(date[:7] == stamp and last <= day <= 31 and day > 0)
            last = day
            seen.add(day)
            rows += 1
            if day > 29:
                continue
            if value not in memo:
                memo[value] = grocery.cents(value)
            amount = memo[value]
            key = shop, item
            if day > 15 and key not in slots:
                continue
            if key not in slots:
                slots[key] = [None] * 29
            values = slots[key]
            prev = values[day - 1]
            if prev is not None:
                if prev == amount:
                    duplicates += 1
                else:
                    conflict += 1
                    amount = 0
            values[day - 1] = amount
    check(15 in seen)
    for (shop, item), values in slots.items():
        if values[14]:
            n = sum(bool(p) for p in values[:14])
            if n:
                path_data = [(i * DAY, p or 0) for i, p in enumerate(values[14:])]
                boards[shop][int(item)] = (n, path_data)
    return {
        "file": path.name,
        "sha256": grocery.digest(path),
        "rows": rows,
        "missingDays": sorted(set(range(1, 32)) - seen),
        "conflicts": conflict,
        "duplicates": duplicates,
        "periods": {period: summarize(boards, PERIODS["food"])},
        "small": summarize(boards, PERIODS["food"], 16)
        if period.startswith("2026-")
        else None,
    }


def series(row, counts):
    """A contradictory quote blocks at its timestamp, never before it."""
    station = fuel.fuel.station
    quotes = {}
    stops = Counter()
    for elem in row.findall('./prix[@id="1"]'):
        check(elem.get("nom") == "Gazole")
        t = station.instant(elem.attrib["maj"])
        p = station.amount(elem.attrib["valeur"])
        if t in quotes and quotes[t] != p:
            counts["conflicts"] += 1
            quotes[t] = 0
        else:
            quotes[t] = p
    for elem in row.findall('./rupture[@id="1"]') + row.findall("fermeture"):
        if not elem.attrib:
            continue
        start = station.instant(elem.attrib["debut"])
        counts["stops"] += 1
        stops[start] += 1
        if elem.get("fin"):
            end = station.instant(elem.attrib["fin"])
            if end <= start:
                counts["badStops"] += 1
            else:
                stops[end] -= 1
    prices = []
    times = []
    updates = []
    level = off = 0
    for t in sorted(quotes.keys() | stops.keys()):
        off += stops[t]
        check(off >= 0)
        if off:
            level = 0
        elif t in quotes:
            level = quotes[t]
            if level:
                updates.append(t)
        if not prices or prices[-1] != level:
            times.append(t)
            prices.append(level)
    return updates, times, prices


def fuel_panel(data, start):
    updates, times, prices = data
    i = bisect_right(times, start)
    if not i or not prices[i - 1]:
        return None
    prior = updates[
        bisect_right(updates, start - 14 * DAY) : bisect_right(updates, start)
    ]
    if not prior:
        return None
    n = len({(start - t) // DAY for t in prior})
    path = [(0, prices[i - 1])]
    for j in range(i, len(times)):
        if times[j] > start + 14 * DAY:
            break
        path.append((times[j] - start, prices[j]))
    return n, path


def fuels(path, year):
    check(sha(path.read_bytes()) == fuel.ARCHIVES[year])
    starts = {m: fuel.fuel.station.instant(f"{year}-{m}-15T12:00:00") for m in MONTHS}
    boards = {m: defaultdict(dict) for m in MONTHS}
    seen = set()
    counts = Counter()
    with (
        ZipFile(path) as archive,
        archive.open(f"PrixCarburants_annuel_{year}.xml") as stream,
    ):
        for _, row in ElementTree.iterparse(stream):
            if row.tag != "pdv":
                continue
            key = row.attrib["id"]
            check(key not in seen)
            seen.add(key)
            prefix = row.attrib["cp"][:2]
            counts["dieselRows"] += len(row.findall('./prix[@id="1"]'))
            trace = series(row, counts)
            for month, start in starts.items():
                candidate = fuel_panel(trace, start)
                if candidate:
                    boards[month][prefix][key] = candidate
            row.clear()
    return {
        "file": path.name,
        "sha256": fuel.ARCHIVES[year],
        "stations": len(seen),
        "records": counts,
        "periods": {
            f"{year}-{m}": summarize(boards[m], PERIODS["fuel"]) for m in MONTHS
        },
    }


def task(data):
    folder, key = data
    if key in FOOD:
        return foods(folder / "prices-grocery" / f"pricecatcher_{key}.csv", key)
    return fuels(folder / "station-prices" / f"{key}.zip", key)


def totals(records, periods):
    combined = {str(h): Counter() for h in periods}
    for record in records.values():
        for part in record["periods"].values():
            for h, n in part["cases"].items():
                combined[h].update(n)
    return combined


def replay(folder):
    inputs = [(folder, key) for key in chain(FOOD, FUEL)]
    with ProcessPoolExecutor(max_workers=5, mp_context=get_context("spawn")) as pool:
        runs = dict(zip(chain(FOOD, FUEL), pool.map(task, inputs), strict=True))
    result = {"sources": sources(), "domains": {}}
    for name, keys in (("food", FOOD), ("fuel", FUEL)):
        records = {k: runs[k] for k in keys}
        result["domains"][name] = {
            "files": records,
            "combined": totals(records, PERIODS[name]),
        }
    return result


def validate(c, size=SIZE):
    check(all(type(v) is int and v >= 0 for v in c.values()))
    n = c["panels"]
    total = n * size
    check(
        c["fullRows"] == total and c["withGap"] == c["returned"] + c["absent"] <= total
    )
    check(c["finalRows"] <= c["peakRows"] <= c["bothRows"] <= total)
    check(c["bothRows"] <= c["historyRows"])
    check(c["peakRows"] == c["finalRows"] + c["unseenChange"])
    check(c["unseenChange"] <= c["churn"] <= total - c["finalRows"])
    check(c["live"] + c["noChanges"] <= n)
    check(c["peakLarger"] <= n and c["historyLarger"] <= n and c["peakWins"] <= n)
    check(c["adaptive"] <= min(c["peakCost"], c["historyCost"]))
    for policy in POLICY:
        check(c[policy + "Json"] >= 2 * n)
        check(c[policy + "Cost"] == c[policy + "Gzip"] + n * OVERHEAD)
    for rate in (95, 100):
        target = c[f"target{rate}"]
        check(
            c[f"complete{rate}"]
            <= c[f"continuous{rate}"]
            <= target
            <= c[f"eligible{rate}"]
            <= total - c["absent"]
        )
        check(c[f"same{rate}"] <= target)
        check(c[f"direct{rate}"] == (target if rate == 95 else 0))
    check(c["target95"] == c["eligible95"])
    check(c["same100"] == c["unseenChange"] and not c["same95"])


def verify(doc):
    check(doc["sources"] == sources() and set(doc["domains"]) == set(PERIODS))
    for domain, periods in PERIODS.items():
        result = doc["domains"][domain]
        records = result["files"]
        check(set(records) == set(FOOD if domain == "food" else FUEL))
        for key, record in records.items():
            if domain == "food":
                check(
                    record["rows"] > 0 and record["file"] == f"pricecatcher_{key}.csv"
                )
                check(set(record["periods"]) == {key})
            else:
                check(record["sha256"] == fuel.ARCHIVES[key])
                check(set(record["periods"]) == {f"{key}-{m}" for m in MONTHS})
                check(record["records"]["dieselRows"] > record["stations"])
            for part in record["periods"].values():
                cases = part["cases"]
                check(set(cases) == set(map(str, periods)))
                if domain == "food" and key.startswith("2026-"):
                    check(not any(cases.values()))
                    small = record["small"]
                    check(part["offered"] == small["offered"])
                    check(set(small["cases"]) == set(map(str, periods)))
                    for c in small["cases"].values():
                        check(0 < c["panels"] <= small["offered"])
                        validate(c, 16)
                    continue
                panels = cases[str(periods[0])]["panels"]
                check(0 < panels <= part["offered"])
                rows = 0
                for h in periods:
                    c = cases[str(h)]
                    check(c["panels"] == panels and c["historyRows"] >= rows)
                    rows = c["historyRows"]
                    validate(c)
        check(result["combined"] == totals(records, periods))
        for c in result["combined"].values():
            validate(c)


def read():
    raw = OUT.read_bytes()
    check(sha(raw) == PIN)
    doc = json.loads(raw)
    verify(doc)
    return doc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw", action="store_true")
    parser.add_argument("--archives", type=Path, default=ROOT / "artifacts")
    args = parser.parse_args()
    doc = read()
    if args.raw:
        check(encode(doc) == encode(replay(args.archives)))
    for name, domain in doc["domains"].items():
        c = domain["combined"]["336"]
        print(
            name,
            c["panels"],
            c["target100"],
            c["continuous100"],
            c["historyCost"],
            c["bothCost"],
        )


if __name__ == "__main__":
    main()
