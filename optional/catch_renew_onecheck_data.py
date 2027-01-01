"""Offline measurements of opportunity identity, independent of worker retries."""

import argparse
import json
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from hashlib import sha256
from multiprocessing import get_context
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile

from . import catch_renew_relaycart_history as carts
from . import catch_renew_tracegap_data as fuel
from . import catch_seen_history as seen

ROOT = seen.ROOT
PLAN = ROOT / "research/catch-renew-onecheck-data-plan.ko.md"
OUT = ROOT / "results/measured/catch-renew-onecheck-data.json"
PIN = "01283a78bc1d145b40c9685872d4d62c7dab6a0ddb10659ada2202fb9bf1516a"
YEARS = ("2022", "2025")
GOALS = ("issuer", "terms", "issuerLow")
STEPS = (1, 3, 7)
STRATEGIES = (
    "sku",
    "revision",
    "week",
    "price",
    "start",
    "end",
    "period",
    "terms",
    "number",
    "issuer",
    "issuerPrice",
    "continuousPrice",
    "continuousTerms",
    "startPrice",
    "startLow",
    "issuerLow",
)
FUEL_KEYS = (
    "sku",
    "revision",
    "date",
    "week",
    "price",
    "observedRun",
    "observedRunPrice",
    "stopSignal",
    "peakSignal",
    "bothSignals",
    "interval",
)


def check(ok):
    if not ok:
        raise ValueError("onecheck study invariant failed")


def counts(names):
    return Counter(dict.fromkeys(names, 0))


def matrix(keys):
    return {name: counts(("kept", "miss", "extra")) for name in keys}


def measure(result, labels, keys):
    """Keep first success for each key online, measure coverage by truth afterwards."""
    truth = set(labels)
    for mode, proposals in zip(result, keys, strict=True):
        selected = {}
        for key, label in zip(proposals, labels, strict=True):
            selected.setdefault(key, label)
        covered = len(set(selected.values()))
        result[mode]["kept"] += len(selected)
        result[mode]["miss"] += len(truth) - covered
        result[mode]["extra"] += len(selected) - covered
    return len(truth)


def panel():
    return {
        "counts": counts(
            (
                "sku",
                "requests",
                "issuer",
                "terms",
                "issuerLow",
                "rawNumber",
                "multipleIssuer",
                "sameTermsOtherIssuer",
                "priceEdit",
                "endEdit",
                "bothEdited",
                "reusedNumber",
                "calendarGap",
                "sameDayMore",
            )
        ),
        **{goal: matrix(STRATEGIES) for goal in GOALS},
    }


def offers(report, items):
    """One shop, one SKU, one observation period. Calendar dates are ordinals."""
    stats = report["counts"]
    stats["sku"] += 1
    stats["requests"] += len(items)
    proposals = []
    amount_sets = defaultdict(set)
    end_sets = defaultdict(set)
    issuers = defaultdict(set)
    numbers = defaultdict(set)
    last_price = {}
    last_terms = {}
    minimum = {}
    by_start = {}
    previous = None
    for i, (day, price, number, start, end) in enumerate(items):
        check(
            number
            and start <= day < end
            and price > 0
            and (not i or items[i - 1] < items[i])
        )
        terms = (price, start, end)
        issuer = (number, start)
        minimum[issuer] = min(minimum.get(issuer, price), price)
        by_start[start] = min(by_start.get(start, price), price)
        amount_sets[issuer].add(price)
        end_sets[issuer].add(end)
        issuers[terms].add(issuer)
        numbers[number].add(start)
        if previous is not None:
            stats["sameDayMore"] += int(day == previous)
            stats["calendarGap"] += int(day > previous + 1)
        previous = day
        serial = []
        for key, history in ((price, last_price), (terms, last_terms)):
            when, first = history.get(key, (day, i))
            if day > when + 1:
                first = i
            history[key] = (day, first)
            serial.append(first)
        proposals.append(
            (
                0,
                day,
                (day - 1) // 7,
                price,
                start,
                end,
                (start, end),
                terms,
                number,
                issuer,
                (issuer, price),
                *serial,
                (start, price),
                (start, by_start[start]),
                (issuer, minimum[issuer]),
            )
        )
    stats["rawNumber"] += len(numbers)
    stats["multipleIssuer"] += int(len(amount_sets) > 1)
    stats["sameTermsOtherIssuer"] += sum(len(rows) > 1 for rows in issuers.values())
    stats["reusedNumber"] += sum(len(days) > 1 for days in numbers.values())
    for key, values in amount_sets.items():
        price = len(values) > 1
        end = len(end_sets[key]) > 1
        stats["priceEdit"] += price
        stats["endEdit"] += end
        stats["bothEdited"] += price and end
    keys = list(zip(*proposals, strict=True))
    for goal in GOALS:
        stats[goal] += measure(report[goal], keys[STRATEGIES.index(goal)], keys)


def retail(files):
    history = defaultdict(list)
    audit = counts(
        (
            "files",
            "products",
            "excludedEnd",
            "overlapDays",
            "activeDays",
            "singleDays",
            "rows",
        )
    )
    for path, meta in files:
        audit["files"] += 1
        check(path.stat().st_size == meta["bytes"])
        _, products = seen.clock.snapshot(path, meta)
        day = date.fromisoformat(meta["day"]).toordinal()
        audit["products"] += len(products)
        for sku, rows in products.items():
            active = sorted(
                (
                    price,
                    number,
                    date.fromisoformat(start).toordinal(),
                    date.fromisoformat(end).toordinal(),
                )
                for price, number, start, end in rows
                if meta["day"] < end
            )
            audit["excludedEnd"] += len(rows) - len(active)
            if not active:
                continue
            audit["activeDays"] += 1
            audit["rows"] += len(active)
            audit["overlapDays" if len(active) > 1 else "singleDays"] += 1
            history[sku].extend((day, *row, len(active)) for row in active)
    report = {"audit": audit, "all": panel(), "single": panel()}
    for group in history.values():
        offers(report["all"], [row[:-1] for row in group])
        single = [row[:-1] for row in group if row[-1] == 1]
        if single:
            offers(report["single"], single)
    return report


def behavior(events):
    stats = counts(
        (
            "cart",
            "first",
            "repeat",
            "sameSecond",
            "within5",
            "within300",
            "samePrice",
            "afterReset",
            "afterResetSamePrice",
            "sameSecondAfterReset",
            "within5AfterReset",
            "unknownPrice",
            "changedPrice",
        )
    )
    active = {}
    current = ""
    for day, sku, t, user, event, amount in events:
        if event == 0:
            continue
        if day != current:
            check(day > current)
            active.clear()
            current = day
        key = user, sku
        if event >= 2:
            if key in active:
                active[key][2] = True
            continue
        stats["cart"] += 1
        sec = int(t[:2]) * 3600 + int(t[3:5]) * 60 + int(t[6:])
        if key in active:
            old, price, reset = active[key]
            gap = sec - old
            check(gap >= 0)
            stats["repeat"] += 1
            stats["sameSecond"] += gap == 0
            stats["within5"] += gap <= 5
            stats["within300"] += gap <= 300
            stats["afterReset"] += reset
            stats["sameSecondAfterReset"] += reset and not gap
            stats["within5AfterReset"] += reset and gap <= 5
            if not price or not amount:
                stats["unknownPrice"] += 1
            elif price == amount:
                stats["samePrice"] += 1
                stats["afterResetSamePrice"] += reset
            else:
                stats["changedPrice"] += 1
        else:
            stats["first"] += 1
        active[key] = [sec, amount, False]
    return stats


def shop(folder, store):
    out = {"files": {}}
    out["counts"] = behavior(carts.rows(folder, store, out))
    return out


def stock_report():
    return {
        "audit": counts(
            (
                "stations",
                "automatic",
                "ambiguous",
                "closures",
                "outages",
                "duringStop",
                "dst",
                "eligible",
                "above",
                "events",
                "intervals",
                "afterStop",
                "afterStopSamePrice",
                "afterHigh",
                "priceEdit",
            )
        ),
        **{
            str(step): {
                "counts": counts(
                    (
                        "readings",
                        "requests",
                        "seen",
                        "unseen",
                        "hiddenStop",
                        "hiddenHigh",
                    )
                ),
                "keys": matrix(FUEL_KEYS),
            }
            for step in STEPS
        },
    }


def trace(report, observations):
    """Start all samplers on the same above-budget witness, after registration."""
    stats = report["audit"]
    rows = []
    limit = None
    active = False
    prior = None
    stops = 0
    run = 0
    starts = []
    prices = set()
    for i, (stamp, amount) in enumerate(observations):
        check(amount >= 0 and (not i or stamp > observations[i - 1][0]))
        if limit is None:
            if amount:
                limit = amount
                stats["eligible"] += 1
            continue
        if not rows and amount <= limit:
            continue
        if not rows:
            stats["above"] += 1
        if 0 < amount <= limit:
            if not active:
                if run:
                    if starts[-1] < stops:
                        stats["afterStop"] += 1
                        stats["afterStopSamePrice"] += amount == prior
                    else:
                        stats["afterHigh"] += 1
                starts.append(stops)
                run += 1
                prices.clear()
            prices.add(amount)
            prior = amount
            active = True
        else:
            if not amount:
                stops += 1
            if active:
                stats["priceEdit"] += len(prices) > 1
            active = False
        rows.append((stamp, amount, run if active else 0))
    if active:
        stats["priceEdit"] += len(prices) > 1
    stats["intervals"] += run
    for step in STEPS:
        out = report[str(step)]
        counts = out["counts"]
        proposals = []
        last = None
        stop_key = peak_key = both_key = 0
        for index in range(0, len(rows), step):
            stamp, amount, interval = rows[index]
            counts["readings"] += 1
            if not interval:
                last = None
                continue
            if last is None:
                first = index
            elif interval != last:
                counts[
                    "hiddenStop"
                    if starts[interval - 1] != starts[last - 1]
                    else "hiddenHigh"
                ] += 1
            gap = rows[max(0, index - step + 1) : index + 1]
            stop = any(not value for _, value, _ in gap)
            peak = max(value for _, value, _ in gap)
            if last is None or stop:
                stop_key = index
            if last is None or peak > limit:
                peak_key = index
            if last is None or stop or peak > limit:
                both_key = index
            last = interval
            day = stamp // fuel.DAY + fuel.CLOCK.ORIGIN.toordinal()
            proposals.append(
                (
                    0,
                    index,
                    day,
                    (day - 1) // 7,
                    amount,
                    first,
                    (first, amount),
                    stop_key,
                    peak_key,
                    both_key,
                    interval,
                )
            )
        counts["requests"] += len(proposals)
        viewed = 0
        if proposals:
            keys = list(zip(*proposals, strict=True))
            viewed = measure(out["keys"], keys[-1], keys)
        counts["seen"] += viewed
        counts["unseen"] += run - viewed


def stock(root, year):
    path = root / "station-prices" / f"{year}.zip"
    check(fuel.sha(path.read_bytes()) == fuel.gas.ARCHIVES[year])
    changes = [fuel.CLOCK.instant(f"{year}-{day}T02:00:00") for day in fuel.DAYS[year]]
    report = stock_report()
    stats = report["audit"]
    stations = set()
    with (
        ZipFile(path) as archive,
        archive.open(f"PrixCarburants_annuel_{year}.xml") as stream,
    ):
        for _, row in ElementTree.iterparse(stream):
            if row.tag != "pdv":
                continue
            station = row.attrib["id"]
            check(station not in stations)
            stations.add(station)
            stats["stations"] += 1
            if row.find('./horaires[@automate-24-24="1"]') is not None:
                stats["automatic"] += 1
                sequence = fuel.episodes(row, year, stats)
                if any(d <= t < d + 3600 for t, _ in sequence for d in changes):
                    stats["dst"] += 1
                else:
                    stats["events"] += len(sequence)
                    trace(report, sequence)
            row.clear()
    return report


def failure(total, workers, before, after):
    """Every claimant retries on loss unless fenced out. At most one loss per round."""
    check(workers >= 1 and total >= before + after and min(before, after) >= 0)
    lost = before + after

    def cost(attempts, checks, delivered, extra):
        return {
            "attempts": attempts,
            "checks": checks,
            "receipts": delivered,
            "missed": total - delivered + extra,
            "extraReceipts": extra,
            "extraChecks": max(0, checks - total),
        }

    return {
        "local": cost(
            total * workers + lost,
            total * workers + after,
            total * workers,
            total * (workers - 1),
        ),
        "permanent": cost(total, total - before, total - lost, 0),
        "retry": cost(total + lost, total + after, total, 0),
        "sharedReceipt": cost(total + lost, total, total, 0),
    }


def workers(total):
    out = {}
    for n in (1, 2, 4, 8):
        out[str(n)] = {"ok": failure(total, n, 0, 0)}
        for divisor in (100, 10):
            k = total // divisor
            rate = str(100 // divisor)
            out[str(n)]["before" + rate] = failure(total, n, k, 0)
            out[str(n)]["after" + rate] = failure(total, n, 0, k)
    return out


def sources():
    raw = Path(__file__).read_bytes()
    tag = f'PIN = "{PIN}"'.encode()
    check(raw.count(tag) == 1)
    retailer = seen.clock.nativehistory
    modules = (
        seen,
        seen.terms,
        seen.clock,
        retailer,
        retailer.h,
        retailer.h.a,
        retailer.h.a.h,
        retailer.h.a.c,
        carts,
        fuel,
        fuel.gas,
        fuel.gas.price,
        fuel.CLOCK,
    )
    return {
        "script": sha256(raw.replace(tag, b"PIN = " + b'""')).hexdigest(),
        "plan": seen.clock.digest(PLAN),
        "extension": seen.clock.digest(
            PLAN.with_name("catch-renew-onecheck-data-extension.ko.md")
        ),
        "parsers": {
            module.__name__: seen.clock.digest(Path(module.__file__))
            for module in modules
        },
        "retail": {
            "files": {
                name: [
                    meta | {"path": str(path.relative_to(ROOT / "artifacts"))}
                    for path, meta in files
                ]
                for name, files in seen.sources().items()
            },
            "credit": seen.CREDIT
            | {
                "changes": "Aggregate offer identity comparisons. Research only, non-commercial."
            },
        },
        "stock": {
            "files": {year: fuel.gas.ARCHIVES[year] for year in YEARS},
            "credit": fuel.gas.sources()["credit"]
            | {
                "source": "Ministère de l’Économie, Prix des carburants, France. 2022 and 2025.",
                "changes": "Station-year diesel quote and outage transitions, simulated cap, sampling and episode labels.",
            },
        },
        "behavior": carts.credit()
        | {
            "use": "Research only. Aggregate cart returns with observed intermediate resets. No raw events or identifiers."
        },
    }


def totals(rows):
    if type(rows[0]) is int:
        return sum(rows)
    check(all(row.keys() == rows[0].keys() for row in rows))
    return {key: totals([row[key] for row in rows]) for key in rows[0]}


def assemble(data):
    data["retail"]["total"] = totals(list(data["retail"].values()))
    data["stock"]["total"] = totals(list(data["stock"].values()))
    data["workers"] = workers(data["retail"]["total"]["all"]["counts"]["issuer"])
    return data | {"sources": sources()}


def raw(archives, folder):
    with ProcessPoolExecutor(max_workers=6, mp_context=get_context("spawn")) as pool:
        jobs = {
            "retail": {
                name: pool.submit(
                    retail,
                    [
                        (archives / path.relative_to(ROOT / "artifacts"), meta)
                        for path, meta in files
                    ],
                )
                for name, files in seen.sources().items()
            },
            "stock": {year: pool.submit(stock, archives, year) for year in YEARS},
            "behavior": {name: pool.submit(shop, folder, name) for name in carts.FILES},
        }
        return assemble(
            {
                group: {key: job.result() for key, job in cases.items()}
                for group, cases in jobs.items()
            }
        )


def valid_counts(obj):
    if isinstance(obj, dict):
        check(obj)
        for row in obj.values():
            valid_counts(row)
    else:
        check(type(obj) is int and obj >= 0)


def verify_matrix(result, keys, observed, goal):
    check(set(result) == set(keys))
    check(observed >= goal)
    for row in result.values():
        check(row.keys() == {"kept", "miss", "extra"})
        check(row["kept"] <= observed and row["miss"] <= goal)
        check(row["kept"] == goal - row["miss"] + row["extra"])


def verify_panel(report):
    audit = report["audit"]
    check(audit["activeDays"] == audit["overlapDays"] + audit["singleDays"])
    check(audit["activeDays"] + audit["overlapDays"] <= audit["rows"])
    check(audit["activeDays"] <= audit["products"])
    for name, n in (("all", audit["rows"]), ("single", audit["singleDays"])):
        group = report[name]
        stats = group["counts"]
        check(stats["requests"] == n)
        check(stats["sameDayMore"] == (n - audit["activeDays"] if name == "all" else 0))
        check(
            stats["sku"] + stats["multipleIssuer"]
            <= stats["issuer"]
            <= stats["issuerLow"]
            <= n
        )
        check(
            stats["sku"]
            <= stats["rawNumber"]
            <= stats["issuer"] - stats["reusedNumber"]
        )
        check(stats["sameTermsOtherIssuer"] <= stats["terms"])
        check(stats["bothEdited"] <= min(stats["priceEdit"], stats["endEdit"]))
        for goal in GOALS:
            matrix_row = group[goal]
            verify_matrix(matrix_row, STRATEGIES, n, stats[goal])
            check(
                matrix_row[goal]["kept"] == stats[goal]
                and matrix_row[goal]["miss"] == 0
            )
            check(
                matrix_row["sku"]["kept"] == stats["sku"]
                and not matrix_row["sku"]["extra"]
            )
            check(matrix_row["number"]["kept"] == stats["rawNumber"])
            check(matrix_row["revision"]["kept"] == n - stats["sameDayMore"])
            check(
                all(
                    row["kept"] == group["issuer"][key]["kept"]
                    for key, row in matrix_row.items()
                )
            )
        issuer = group["issuer"]
        check(issuer["number"]["extra"] == issuer["start"]["extra"] == 0)
        check(issuer["issuerPrice"]["extra"] >= stats["priceEdit"])
        check(issuer["issuerLow"]["miss"] == issuer["issuerPrice"]["miss"] == 0)
        check(issuer["issuerLow"]["kept"] <= issuer["issuerPrice"]["kept"])
        check(
            issuer["start"]["kept"]
            <= issuer["period"]["kept"]
            <= issuer["terms"]["kept"]
        )
        check(
            issuer["start"]["kept"]
            <= issuer["startPrice"]["kept"]
            <= issuer["terms"]["kept"]
        )
        if name == "single":
            check(issuer["revision"]["miss"] == 0)
    check(report["single"]["counts"]["issuer"] <= report["all"]["counts"]["issuer"])


def verify_stock(report):
    audit = report["audit"]
    check(
        audit["stations"] >= audit["automatic"] >= audit["eligible"] >= audit["above"]
    )
    starts = audit["intervals"] - audit["afterHigh"] - audit["afterStop"]
    check(0 <= starts <= audit["above"])
    check(audit["afterStopSamePrice"] <= audit["afterStop"])
    check(audit["priceEdit"] <= audit["intervals"])
    for step in STEPS:
        row = report[str(step)]
        count, keys = row["counts"], row["keys"]
        check(count["requests"] <= count["readings"] <= audit["events"])
        check(count["seen"] + count["unseen"] == audit["intervals"])
        verify_matrix(keys, FUEL_KEYS, count["requests"], count["seen"])
        check(
            keys["revision"]["kept"] == count["requests"]
            and not keys["revision"]["miss"]
        )
        for name in ("interval", "bothSignals"):
            check(keys[name]["miss"] == keys[name]["extra"] == 0)
        check(keys["observedRun"]["miss"] == count["hiddenStop"] + count["hiddenHigh"])
        check(keys["stopSignal"]["miss"] == count["hiddenHigh"])
        check(keys["peakSignal"]["miss"] <= count["hiddenStop"])
        check(
            all(
                not keys[name]["extra"]
                for name in ("observedRun", "stopSignal", "peakSignal")
            )
        )
        if step == 1:
            check(count["unseen"] == keys["observedRun"]["miss"] == 0)


def verify_behavior(report, store):
    stats = report["counts"]
    check(report["files"].keys() == carts.FILES[store].keys())
    check(stats["cart"] == stats["first"] + stats["repeat"])
    check(
        stats["repeat"]
        == stats["unknownPrice"] + stats["samePrice"] + stats["changedPrice"]
    )
    check(
        stats["sameSecond"] <= stats["within5"] <= stats["within300"] <= stats["repeat"]
    )
    check(
        stats["sameSecondAfterReset"]
        <= stats["within5AfterReset"]
        <= stats["afterReset"]
        <= stats["repeat"]
    )
    check(
        stats["sameSecondAfterReset"] <= stats["sameSecond"]
        and stats["within5AfterReset"] <= stats["within5"]
    )
    check(stats["afterResetSamePrice"] <= min(stats["afterReset"], stats["samePrice"]))
    check(stats["cart"] <= sum(row["cart"] for row in report["files"].values()))


def verify(doc):
    check(set(doc) == {"retail", "stock", "sources", "behavior", "workers"})
    check(doc["sources"] == sources())
    for key in ("retail", "stock", "behavior", "workers"):
        valid_counts(doc[key])
    for section, names, test in (
        ("retail", seen.sources(), verify_panel),
        ("stock", YEARS, verify_stock),
    ):
        check(set(doc[section]) == set(names) | {"total"})
        check(doc[section]["total"] == totals([doc[section][k] for k in names]))
        for group in doc[section].values():
            test(group)
    for name, files in seen.sources().items():
        check(doc["retail"][name]["audit"]["files"] == len(files))
    check(doc["behavior"].keys() == carts.FILES.keys())
    for store, report in doc["behavior"].items():
        verify_behavior(report, store)
    check(doc["workers"] == workers(doc["retail"]["total"]["all"]["counts"]["issuer"]))


def read():
    payload = OUT.read_bytes()
    check(sha256(payload).hexdigest() == PIN)
    doc = json.loads(payload)
    verify(doc)
    return doc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--raw",
        action="store_true",
        help="Recompute from locally held archives and compare",
    )
    parser.add_argument("--archives", type=Path, default=ROOT / "artifacts")
    parser.add_argument("--cart-folder", type=Path)
    args = parser.parse_args()
    doc = read()
    if args.raw:
        if not args.cart_folder:
            parser.error("--raw requires --cart-folder")
        check(doc == raw(args.archives, args.cart_folder))
    primary = doc["retail"]["total"]["all"]
    print(
        json.dumps(
            {
                "verified": "aggregate+raw" if args.raw else "aggregate",
                "offerRows": primary["counts"]["requests"],
                "issuerEpisodes": primary["counts"]["issuer"],
                "termsForIssuer": primary["issuer"]["terms"],
                "numberForIssuer": primary["issuer"]["number"],
                "issuerForTerms": primary["terms"]["issuer"],
                "stockThirdReading": doc["stock"]["total"]["3"]["counts"],
                "sameDayRepeatCart": {
                    name: report["counts"]["repeat"]
                    for name, report in doc["behavior"].items()
                },
            },
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
