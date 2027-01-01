"""Aggregate a public clothing clickstream without exporting any session or product key."""

import argparse
import csv
import hashlib
import io
import json
import math
import urllib.request
import zipfile
from collections import Counter, defaultdict
from datetime import date, timedelta
from functools import cache
from pathlib import Path

URL = "https://archive.ics.uci.edu/static/public/553/clickstream%2Bdata%2Bfor%2Bonline%2Bshopping.zip"
DIGEST = "de43f67460aeb49fd879cb7db3d7d654a5f83e8d6ec466820573ef8a6255a7c6"
HEADER = "year;month;day;order;country;session ID;page 1 (main category);page 2 (clothing model);colour;location;model photography;price;price 2;page"
REPORT = Path(__file__).resolve().parents[1] / "results/watcher-overlap.json"
SOURCE = "10.24432/C5QK7X"
UNCERTAIN = frozenset((12, 43, 44, 45, 46, 47))
DURATIONS = (1, 7, 28)
SIGNALS = ("seen", "repeat", "return", "first_return")
RATES = (100, 10, 1)


def rows(blob):
    if hashlib.sha256(blob).hexdigest() != DIGEST:
        raise ValueError("Expected UCI 553 original ZIP")
    with (
        zipfile.ZipFile(io.BytesIO(blob)) as archive,
        archive.open("e-shop clothing 2008.csv") as data,
    ):
        reader = csv.reader(
            io.TextIOWrapper(data, encoding="ascii", newline=""), delimiter=";"
        )
        if next(reader) != HEADER.split(";"):
            raise ValueError("Unknown UCI columns")
        for row in reader:
            if len(row) != 14:
                raise ValueError("Unexpected number of columns")
            day = date(*map(int, row[:3]))
            yield (
                day,
                int(row[3]),
                int(row[4]),
                int(row[5]),
                row[7],
                int(row[8]),
                int(row[11]),
            )


def collect(events):
    sessions = {}
    catalog = {}
    totals = Counter()
    for day, number, country, session, model, color, price in events:
        d, c, sequence = sessions.setdefault(session, (day, country, []))
        if (
            (d, c) != (day, country)
            or number != len(sequence) + 1
            or not 1 <= country <= 47
        ):
            raise ValueError("Unexpected session")
        if catalog.setdefault(model, (color, price)) != (color, price):
            raise ValueError("Ambiguous product")
        sequence.append(model)
        totals["clicks"] += 1
    totals["sessions"] = len(sessions)
    totals["models"] = len(catalog)
    buckets = defaultdict(lambda: defaultdict(Counter))
    for day, country, sequence in sessions.values():
        region = None if country in UNCERTAIN else country
        totals["unresolved_sessions"] += int(region is None)
        counts = Counter(sequence)
        repeated = {model for model, n in counts.items() if n >= 2}
        visited = set()
        returned = {}
        last = None
        for model in sequence:
            if last != model and model in visited:
                returned.setdefault(model, None)
            visited.add(model)
            last = model
        groups = (visited, repeated, returned, tuple(returned)[:1])
        for label, chosen in zip(SIGNALS, groups, strict=True):
            totals[label + "_sessions"] += int(bool(chosen))
            totals[label + "_interests"] += len(chosen)
            for model in chosen:
                buckets[day][label][region, model] += 1
    return buckets, dict(totals)


def group_hist(counts, by_market):
    if by_market:
        # Unknown or non-geographic codes are never pooled with one another.
        hist = Counter()
        for (region, _), n in counts.items():
            if region is None:
                hist[1] += n
            else:
                hist[n] += 1
        return hist
    model_only = Counter()
    for (_, model), n in counts.items():
        model_only[model] += n
    return Counter(model_only.values())


def bundle_hist(active, grouping):
    """Each selected session has just one watch in this sensitivity analysis."""
    packed = Counter()
    local = Counter()
    for (region, model), n in active.items():
        # Unresolved visitors keep individual, single-model requests.
        if region is None:
            packed[1, 1] += n
        else:
            local[region, grouping[model]] += n
    for (_, (_, width)), n in local.items():
        packed[width, n] += 1
    return packed


def long_run(buckets):
    first, last = min(buckets), max(buckets)
    # Compare all durations on the same evaluation dates. Skip incomplete histories.
    snapshots = []
    for i in range(max(DURATIONS), (last - first).days + 1):
        day = first + timedelta(days=i)
        prior = [day - timedelta(days=d) for d in range(1, max(DURATIONS) + 1)]
        if day in buckets and all(t in buckets for t in prior):
            snapshots.append(prior)
    if not snapshots:
        raise ValueError("No complete historical intervals")
    histograms = {}
    # Retrospective list of distinct catalog codes. No popularity-based sorting.
    models = sorted(
        {model for bucket in buckets.values() for _, model in bucket["seen"]}
    )
    layout = {
        width: {
            model: (i // width, min(width, len(models) - i // width * width))
            for i, model in enumerate(models)
        }
        for width in (1, 8, 32, 217)
    }
    pages = {}
    for label in SIGNALS:
        for days in DURATIONS:
            hist = {k: Counter() for k in ("model", "market")}
            bundles = {k: Counter() for k in layout} if label == "first_return" else {}
            for past in snapshots:
                active = Counter()
                for day in past[:days]:
                    active.update(buckets[day].get(label, {}))
                for key, values in hist.items():
                    values.update(group_hist(active, key == "market"))
                for width, grouped in bundles.items():
                    grouped.update(bundle_hist(active, layout[width]))
            for width, freq in bundles.items():
                pages[f"{days}.{width}"] = [
                    [size, n, count] for (size, n), count in sorted(freq.items())
                ]
            histograms[f"{label}.{days}"] = {
                k: {str(n): v for n, v in h.items()} for k, h in hist.items()
            }
    return {
        "first": first.isoformat(),
        "last": last.isoformat(),
        "dates": len(buckets),
        "snapshots": len(snapshots),
        "histograms": histograms,
        "bundles": pages,
    }


@cache
def mass(n, p):
    # Given a participating watch, how many OTHER sessions choose this variant?
    # Binomial expansion has no cross-session identity assumptions beyond the
    # specified independent enrollment and uniform assignment in the scenario.
    if p == 1:
        return int(n == 1), int(n >= 10), int(n >= 64)
    single = (1 - p) ** (n - 1)
    if n < 10:
        return single, 0, 0
    # Evaluate the upper tail directly, including very small probabilities.
    coefficient = math.comb(n - 1, 9)
    vals = []
    for j in range(9, n):
        vals.append(coefficient * p**j * (1 - p) ** (n - 1 - j))
        coefficient = coefficient * (n - 1 - j) // (j + 1)
    return single, math.fsum(vals), math.fsum(vals[54:])


def stats(raw, rate, sizes=1):
    if rate not in RATES or sizes not in (1, 4):
        raise ValueError("Unknown scenario")
    hist = {int(n): freq for n, freq in raw.items()}
    if not hist or any(n < 1 or type(f) != int or f < 1 for n, f in hist.items()):
        raise ValueError("Invalid grouped counts")
    p = rate / 100
    q = p / sizes
    count = sum(n * f for n, f in hist.items())
    active = p * count
    occupied = math.fsum(sizes * f * (1 - (1 - q) ** n) for n, f in hist.items())
    shares = [
        math.fsum(n * f * mass(n, q)[i] for n, f in hist.items()) / count
        for i in range(3)
    ]

    # Two follow-up GETs per active key. Conditional private carts cannot be pooled.
    def factor(cart_rate):
        return round((2 + cart_rate) * active / (2 * occupied + cart_rate * active), 6)

    return {
        "watch_days": round(active, 5),
        "key_days": round(occupied, 5),
        "public_factor": factor(0),
        "with_one_cart_in_ten": factor(0.1),
        "with_one_cart_each": factor(1),
        "alone": round(shares[0], 9),
        "in_10_plus": round(shares[1], 9),
        "in_64_plus": round(shares[2], 9),
    }


def summarize(histograms):
    result = {}
    for name, cell in histograms.items():
        sizes = {k: sum(int(n) * f for n, f in h.items()) for k, h in cell.items()}
        if sizes["model"] != sizes["market"]:
            raise ValueError("Country split changed the denominator")
        result[name] = {
            f"{label}.p{rate}": stats(cell[scope], rate, n)
            for label, scope, n in (
                ("model", "model", 1),
                ("market", "market", 1),
                ("size4", "market", 4),
            )
            for rate in RATES
        }
    return result


def page_sensitivity(bundles):
    output = {}
    for group, table in bundles.items():
        if not table or not all(
            type(i) == int and i >= 1 for row in table for i in row
        ):
            raise ValueError("Invalid bundle occupancy")
        for rate in RATES:
            p = rate / 100
            readers = p * sum(n * count for _, n, count in table)
            occupied = math.fsum((1 - (1 - p) ** n) * count for _, n, count in table)
            delivered = math.fsum(
                size * (1 - (1 - p) ** n) * count for size, n, count in table
            )

            # A fixed request/response header cost of four rows (sensitivity
            # only). A checked item has revision probability r per interval.
            def traffic(r, readers=readers, occupied=occupied, delivered=delivered):
                return round((4 * occupied + r * delivered) / ((4 + r) * readers), 6)

            output[f"{group}.p{rate}"] = {
                "watch_days": round(readers, 5),
                "key_days": round(occupied, 5),
                "public_factor": round(readers / occupied, 6),
                "with_one_cart_in_ten": round(
                    2.1 * readers / (2 * occupied + 0.1 * readers), 6
                ),
                "with_one_cart_each": round(3 * readers / (2 * occupied + readers), 6),
                "rows_per_reader": round(delivered / readers, 6),
                "traffic_delta_1_percent": traffic(0.01),
                "traffic_delta_10_percent": traffic(0.1),
                "traffic_full": traffic(1),
            }
    return output


def analyze(blob):
    buckets, totals = collect(rows(blob))
    output = long_run(buckets)
    output["source"] = SOURCE
    output["sha256"] = DIGEST
    output["totals"] = totals
    output["projections"] = summarize(output["histograms"])
    output["page_sensitivity"] = page_sensitivity(output["bundles"])
    return output


def encode(item):
    return (json.dumps(item, sort_keys=True, indent=2) + "\n").encode()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument(
        "--save", action="store_true", help="Save only project-level summaries"
    )
    action.add_argument("--check", action="store_true")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--archive", type=Path)
    source.add_argument(
        "--fetch", action="store_true", help="Load UCI 553 into RAM over HTTPS"
    )
    args = parser.parse_args()
    if args.fetch:
        with urllib.request.urlopen(URL, timeout=30) as response:
            blob = response.read(1024 * 1024)
    elif args.archive:
        with args.archive.open("rb") as file:
            blob = file.read(1024 * 1024)
    elif args.save:
        parser.error("Need --fetch or --archive to save")
    else:
        saved = json.loads(REPORT.read_bytes())
        if summarize(saved["histograms"]) != saved["projections"]:
            raise SystemExit("Recalculation mismatch")
        if page_sensitivity(saved["bundles"]) != saved["page_sensitivity"]:
            raise SystemExit("Bundle mismatch")
        print("Saved histograms and projections agree.")
        return
    result = analyze(blob)
    if args.save:
        REPORT.write_bytes(encode(result))
    elif REPORT.read_bytes() != encode(result):
        raise SystemExit("Clickstream aggregate mismatch")
    print(result["totals"], result["snapshots"])


if __name__ == "__main__":
    main()
