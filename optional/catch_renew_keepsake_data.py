"""Replay long public histories at variable enrollment dates and caps."""

import argparse
import json
from bisect import bisect_left
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
from itertools import chain, pairwise
from multiprocessing import get_context
from pathlib import Path
from struct import pack
from xml.etree import ElementTree
from zipfile import ZipFile

from . import catch_renew_calendar as digital
from . import catch_renew_tracegap_data as fuel

ROOT = digital.ROOT
PLAN = ROOT / "research/catch-renew-keepsake-data-plan.ko.md"
OUT = ROOT / "results/measured/catch-renew-keepsake-data.json"
PIN = "584cd183015d408ecb9cdb8129d2fc7e95db804c7585736a73c4d1d61b7ba0b4"
LOW = 64
RATES = ("registered", "minus5pct", "plus5pct", "minus50")
METRICS = (
    "queries",
    "eligible",
    "yes",
    "atRegistration",
    "age",
    "lost",
    "gained",
    "differentWitness",
)
FIRST = ("bitFalsePositive", "bitFalseNegative", "bitSupported", "bitSupportedYes")
CLOCK = fuel.CLOCK


def check(ok):
    if not ok:
        raise ValueError("Verify the recorded-price summary or threshold decisions")


def digest(data):
    return sha256(data).hexdigest()


def sources():
    raw = Path(__file__).read_bytes()
    tag = f'PIN = "{PIN}"'.encode()
    check(raw.count(tag) == 1)
    return {
        "script": digest(raw.replace(tag, b"PIN = " + b'""')),
        "plan": digest(PLAN.read_bytes()),
        "parsers": {
            m.__name__: digest(Path(m.__file__).read_bytes())
            for m in (
                digital,
                digital.model,
                digital.source,
                fuel,
                fuel.gas,
                fuel.gas.price,
                CLOCK,
            )
        },
        "calendar": digest(digital.INPUTS.read_bytes()),
        "fuel": fuel.gas.ARCHIVES,
        "credits": [
            fuel.gas.sources()["credit"]
            | {
                "changes": "Annual diesel notice histories at automatic outlets. Thresholds, enrollment and serialization are simulated."
            },
            {
                "source": "SteamCozy price snapshots, 2026-07-13 through 2026-09-21 UTC",
                "url": fuel.DIGITAL_URL,
                "changes": "Paid-price observations across 140 exported files, summarized by market.",
            },
        ],
        "minimum": LOW,
    }


def summarize(values):
    """A later equal price provides a later witness. Zero denotes interruption."""
    stop = 0
    points = []
    for i, p in enumerate(values, 1):
        if not p:
            points.clear()
            stop = i
        else:
            while points and points[-1][1] <= p:
                points.pop()
            points.append((i, p))
    return stop, points


def payloads(values, stop, points):
    full = pack(f">{len(values)}I", *values)
    compact = pack(
        f">{2 + 2 * len(points)}I", stop, len(points), *chain.from_iterable(points)
    )
    return full, compact


def run_payload(values):
    """Lossless baseline for unchanged prices. Each pair stores the inclusive run end."""
    runs = [
        (i, p) for i, p in enumerate(values, 1) if i == len(values) or values[i] != p
    ]
    return pack(f">{1 + 2 * len(runs)}I", len(runs), *chain.from_iterable(runs))


def emit(output, number):
    """Unsigned LEB128 for a nonnegative integer."""
    check(number >= 0)
    while number >= 128:
        output.append(128 | (number & 127))
        number >>= 7
    output.append(number)


def zigzag(delta):
    return 2 * delta if delta >= 0 else -2 * delta - 1


def variable(values, stop, points):
    """Equal price differencing on all formats. The revision count is shared."""
    full, runs, compact = bytearray(), bytearray(), bytearray()
    previous = 0
    run_previous = 0
    count = 0
    for i, amount in enumerate(values, 1):
        emit(full, zigzag(amount - previous))
        previous = amount
        count += 1
        if i == len(values) or values[i] != amount:
            emit(runs, count)
            emit(runs, zigzag(amount - run_previous))
            run_previous = amount
            count = 0
    emit(compact, stop)
    emit(compact, len(points))
    index = stop
    previous = 0
    for i, p in points:
        emit(compact, i - index)
        emit(compact, zigzag(p - previous))
        index = i
        previous = p
    return bytes(full), bytes(runs), bytes(compact)


def witness(points, joined, cap):
    """The current available price, when present, is the last point."""
    if not points or points[-1][1] > cap:
        return 0
    j = bisect_left(points, -cap, key=lambda row: -row[1])
    return points[j - 1][0] if j and points[j - 1][0] >= joined else 0


def check_intervals(values, stop, points):
    """Independent full-history reference ordered by price, never by insertion time."""
    wall = max((j for j, p in enumerate(values, 1) if p == 0), default=0)
    check(wall == stop)
    for i, amount in points:
        check(stop < i <= len(values) and values[i - 1] == amount and amount > 0)
    check(all(i < j and a > b for (i, a), (j, b) in pairwise(points)))
    if not values[-1]:
        check(not points)
        return 1
    check(points[-1] == (len(values), values[-1]))
    by_price = {}
    for i, p in enumerate(values[wall:], wall + 1):
        if p >= values[-1]:
            by_price[p] = i
    # A threshold strictly below the current price cannot qualify.
    intervals = int(values[-1] > 1)
    if intervals:
        check(witness(points, 1, values[-1] - 1) == 0)
    latest = 0
    for price in sorted(by_price, reverse=True):
        # This equality covers all joins. A witness earlier than a join
        # is too early and no later witness exists in either representation.
        check(witness(points, 1, price) == latest)
        latest = max(latest, by_price[price])
        intervals += 1
    return intervals


def caps(amount, diesel):
    base = (amount, max(1, 95 * amount // 100), (105 * amount + 99) // 100)
    return (*base, max(1, amount - 50)) if diesel else base


def decisions(values, points, diesel):
    n = len(values)
    end = values[-1]
    names = RATES if diesel else RATES[:-1]
    all_ = [[0] * len(METRICS) for _ in names]
    first = [[0] * (len(METRICS) + len(FIRST)) for _ in names]
    by_amount = {}
    # Prices repeat. A join filters the latest qualifying witness without a rescan.
    for i, amount in enumerate(values[:-1], 1):
        if not amount:
            continue
        if amount not in by_amount:
            by_amount[amount] = [
                (0 < end <= cap, witness(points, 1, cap))
                for cap in caps(amount, diesel)
            ]
        terms = by_amount[amount]
        initial = terms[0][1]
        before = initial >= i
        for k, (eligible, index) in enumerate(terms):
            yes = index >= i
            row = all_[k]
            row[0] += 1
            row[1] += eligible
            row[2] += yes
            row[3] += index == i
            row[4] += n - index if yes else 0
            row[5] += before and not yes
            row[6] += yes and not before
            row[7] += before and yes and index != initial
            if i == 1:
                first[k][: len(METRICS)] = row
    if values[0]:
        bit = False
        for p in values[:-1]:
            bit = bool(p) and (bit or p > values[0])
        for row, cap in zip(first, caps(values[0], diesel), strict=True):
            # Hypothetical stale reuse ignores the original cap restriction.
            prediction = bit and bool(row[1])
            supported = cap == values[0]
            if supported:
                check(prediction == bool(row[2]))
            row[-len(FIRST) :] = [
                int(prediction and not row[2]),
                int(row[2] and not prediction),
                int(supported),
                int(supported and prediction),
            ]
    return {
        group: {
            k: dict(zip(labels, row, strict=True))
            for k, row in zip(names, rows, strict=True)
        }
        for group, rows, labels in (
            ("all", all_, METRICS),
            ("first", first, METRICS + FIRST),
        )
    }


def observe(values, diesel):
    n = len(values)
    check(n >= 2 and all(type(p) is int and p >= 0 for p in values))
    stop, points = summarize(values)
    intervals = check_intervals(values, stop, points)
    full, compact = payloads(values, stop, points)
    runs = run_payload(values)
    smallest = min(len(full), len(runs))
    delta, periods, peaks = variable(values, stop, points)
    less = min(len(delta), len(periods))
    summary = {
        "histories": 1,
        "rows": n,
        "interrupted": int(bool(stop)),
        "finalStop": int(not values[-1]),
        "points": len(points),
        "fullBytes": len(full),
        "compactBytes": len(compact),
        "runsBytes": len(runs),
        "smallerFullBytes": smallest,
        "adaptiveBytes": min(smallest, len(compact)),
        "deltaFull": len(delta),
        "deltaRuns": len(periods),
        "deltaSummary": len(peaks),
        "smallerDeltaFull": less,
        "adaptiveDelta": min(less, len(peaks)),
        "tenfoldVsDelta": int(less >= 10 * len(peaks)),
        "largerVsDelta": int(less < len(peaks)),
        "equalVsDelta": int(less == len(peaks)),
        "tenfoldVsSmaller": int(smallest >= 10 * len(compact)),
        "largerVsSmaller": int(smallest < len(compact)),
        "tenfold": int(len(full) >= 10 * len(compact)),
        "larger": int(len(full) < len(compact)),
        "firstAvailable": int(bool(values[0])),
        "intervals": intervals,
        "constant": int(len(set(values)) == 1),
        "changes": sum(a != b for a, b in pairwise(values)),
        "beforeStop": stop,
    }
    return {"summary": summary, **decisions(values, points, diesel)}


def plus(target, observation, weight=1):
    for key, value in observation.items():
        if isinstance(value, dict):
            plus(target.setdefault(key, {}), value, weight)
        else:
            target[key] = target.get(key, 0) + weight * value


def total(entries):
    result = {}
    for x in entries:
        plus(result, x)
    return result


def capture(group, levels, diesel, freq=1):
    obs = observe(levels, diesel)
    plus(group.setdefault("all", {}), obs, freq)
    cohort = "interrupted" if obs["summary"]["interrupted"] else "unbroken"
    plus(group.setdefault(cohort, {}), obs, freq)
    movement = "flat" if not obs["summary"]["changes"] else "changing"
    plus(group.setdefault(movement, {}), obs, freq)
    length = (
        "64-127" if len(levels) < 128 else "128-255" if len(levels) < 256 else "256+"
    )
    plus(group.setdefault(length, {}), obs, freq)
    # Matched-length sensitivity check. The two slices can overlap.
    width = 256 if diesel else 64
    if len(levels) >= width:
        for label, part in (("prefix", levels[:width]), ("suffix", levels[-width:])):
            plus(group.setdefault(label, {}), observe(part, diesel), freq)


def fuel_file(root, year):
    path = root / "station-prices" / f"{year}.zip"
    check(digest(path.read_bytes()) == fuel.gas.ARCHIVES[year])
    risk = [CLOCK.instant(f"{year}-{day}T02:00:00") for day in fuel.DAYS[year]]
    stats = Counter()
    groups = {}
    seen = set()
    with ZipFile(path) as z, z.open(f"PrixCarburants_annuel_{year}.xml") as stream:
        for _, row in ElementTree.iterparse(stream):
            if row.tag != "pdv":
                continue
            station = row.attrib["id"]
            check(station not in seen)
            seen.add(station)
            stats["rows"] += len(row.findall('./prix[@id="1"]'))
            if row.find('./horaires[@automate-24-24="1"]') is None:
                row.clear()
                continue
            stats["automatic"] += 1
            times = fuel.episodes(row, year, stats)
            row.clear()
            if len(times) < LOW:
                stats["shortOrInvalid"] += 1
            elif any(change <= t < change + 3600 for t, p in times for change in risk):
                stats["clockRisk"] += 1
            else:
                stats["accepted"] += 1
                capture(groups, tuple(p for _, p in times), True)
    stats["stationYears"] = len(seen)
    return {"stats": dict(stats), "groups": groups}


def digital_file(root):
    files = digital.metadata()
    stats = Counter()
    panel = {}
    for i, f in enumerate(files):
        current = digital.read(f, stats, root / "renew-calendar")
        if not i:
            panel = {k: [abs(v)] for k, v in current.items() if v}
            stats["initial"] = len(panel)
            continue
        for k in list(panel):
            p = current.get(k)
            if p:
                panel[k].append(abs(p))
            else:
                del panel[k]
                stats["incomplete"] += 1
    stats["accepted"] = len(panel)
    groups = {}
    for i, market in enumerate(digital.MARKETS):
        histories = Counter(tuple(v) for k, v in panel.items() if k % 8 == i)
        group = {}
        for levels, freq in histories.items():
            check(len(levels) == len(files))
            capture(group, levels, False, freq)
        groups[market] = group
    return {"stats": dict(stats), "markets": groups, "groups": total(groups.values())}


def task(pair):
    root, name = pair
    return fuel_file(root, name) if name in fuel.gas.ARCHIVES else digital_file(root)


def raw(root):
    names = ("digital", *fuel.gas.ARCHIVES)
    with ProcessPoolExecutor(max_workers=5, mp_context=get_context("spawn")) as pool:
        records = dict(
            zip(names, pool.map(task, ((root, k) for k in names)), strict=True)
        )
    market = records.pop("digital")
    return {
        "sources": sources(),
        "digital": market,
        "years": records,
        "diesel": total(records.values()),
    }


def verify_group(group, diesel):
    s = group["summary"]
    n, h, p = s["rows"], s["histories"], s["points"]
    check(n >= h * LOW > 0 and h - s["finalStop"] <= p <= n - s["beforeStop"])
    check(s["finalStop"] <= s["interrupted"] <= h and s["firstAvailable"] <= h)
    check(s["intervals"] >= h and s["constant"] <= h)
    check(s["fullBytes"] == 4 * n and s["compactBytes"] == 8 * (p + h))
    check(s["runsBytes"] == 4 * h + 8 * (s["changes"] + h))
    check(s["adaptiveBytes"] <= min(s["smallerFullBytes"], s["compactBytes"]))
    check(2 * h + 2 * p <= s["deltaSummary"] <= 10 * h + 10 * p)
    check(n <= s["deltaFull"] <= 5 * n)
    check(2 * (s["changes"] + h) <= s["deltaRuns"] <= 10 * (s["changes"] + h))
    check(s["smallerDeltaFull"] <= min(s["deltaFull"], s["deltaRuns"]))
    check(s["adaptiveDelta"] <= min(s["deltaSummary"], s["smallerDeltaFull"]))
    check(s["tenfoldVsDelta"] + s["largerVsDelta"] + s["equalVsDelta"] <= h)
    check(s["smallerFullBytes"] <= min(s["runsBytes"], s["fullBytes"]))
    check(s["tenfoldVsSmaller"] <= s["tenfold"] <= h - s["larger"])
    check(s["larger"] <= s["largerVsSmaller"] <= h - s["tenfoldVsSmaller"])
    for scope in ("first", "all"):
        rows = group[scope]
        registered = rows["registered"]
        queries = registered["queries"]
        if scope == "first":
            check(queries == s["firstAvailable"])
        else:
            check(queries <= n - h and queries >= s["firstAvailable"])
        check(rows.keys() == set(RATES if diesel else RATES[:-1]))
        check(
            not any(
                registered[k]
                for k in ("atRegistration", "lost", "gained", "differentWitness")
            )
        )
        for mode, row in rows.items():
            check(set(row) == set(METRICS + (FIRST if scope == "first" else ())))
            check(
                row["queries"]
                == queries
                >= row["eligible"]
                >= row["yes"]
                >= row["atRegistration"]
            )
            check(row["yes"] + row["lost"] == registered["yes"] + row["gained"])
            check(row["age"] >= row["yes"])
            check(row["yes"] >= row["differentWitness"] + row["gained"])
            if mode == "plus5pct":
                check(
                    row["atRegistration"] == 0
                    and row["eligible"] >= registered["eligible"]
                )
            else:
                check(row["eligible"] <= registered["eligible"])
            if scope == "first":
                check(
                    row["bitSupported"] <= queries
                    and row["bitSupportedYes"] <= min(row["bitSupported"], row["yes"])
                )
                if mode == "registered":
                    check(
                        row["bitSupported"] == queries
                        and row["bitSupportedYes"] == row["yes"]
                    )
                check(row["bitFalseNegative"] <= row["yes"])
                check(row["bitFalsePositive"] <= row["eligible"] - row["yes"])
                if mode in ("registered", "plus5pct"):
                    check(row["bitFalseNegative"] == 0)
                if mode != "plus5pct":
                    check(row["bitFalsePositive"] == 0)


def verify_groups(groups, diesel):
    cohort = groups.get("256+" if diesel else "all")
    if cohort:
        for key in ("prefix", "suffix"):
            summary = groups[key]["summary"]
            check(summary["histories"] == cohort["summary"]["histories"])
            check(summary["rows"] == summary["histories"] * (256 if diesel else 64))
    for group in groups.values():
        verify_group(group, diesel)
    for dimensions in (
        ("changing", "flat"),
        ("interrupted", "unbroken"),
        ("64-127", "128-255", "256+"),
    ):
        check(total(groups[k] for k in dimensions if k in groups) == groups["all"])


def verify(doc):
    check(doc["sources"] == sources())
    check(doc["years"].keys() == fuel.gas.ARCHIVES.keys())
    check(total(doc["years"].values()) == doc["diesel"])
    dig = doc["digital"]
    check(set(dig["markets"]) == set(digital.MARKETS))
    check(total(dig["markets"].values()) == dig["groups"])
    check(total([dig]) == dig and total([doc["years"]]) == doc["years"])
    for dataset in (*doc["years"].values(), doc["diesel"]):
        stats = Counter(dataset["stats"])
        check(
            stats["automatic"]
            == stats["shortOrInvalid"] + stats["clockRisk"] + stats["accepted"]
        )
        check(stats["accepted"] == dataset["groups"]["all"]["summary"]["histories"])
        verify_groups(dataset["groups"], True)
    stats = Counter(dig["stats"])
    check(stats["accepted"] == stats["initial"] - stats["incomplete"])
    check(stats["accepted"] == dig["groups"]["all"]["summary"]["histories"])
    for groups in (*dig["markets"].values(), dig["groups"]):
        verify_groups(groups, False)
        s = groups["all"]["summary"]
        check(s["histories"] * 140 == s["rows"] and not s["interrupted"])


def read():
    payload = OUT.read_bytes()
    check(digest(payload) == PIN)
    data = json.loads(payload)
    verify(data)
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--raw", action="store_true", help="Verify against all local raw archives"
    )
    parser.add_argument("--archives", type=Path, default=ROOT / "artifacts")
    args = parser.parse_args()
    doc = read()
    if args.raw:
        check(raw(args.archives) == doc)
    print(
        json.dumps(
            {name: doc[name]["groups"]["all"] for name in ("diesel", "digital")},
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
