"""Product visits, batched requests and per-seller checks on held-out hourly offers."""

import argparse
import json
import subprocess
from collections import Counter
from itertools import groupby
from pathlib import Path

from tools.sale_times import unique

from . import catch_ring_intraday as prior
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

FILE = ROOT / "results/measured/catch-finish-history.json"
PLAN = ROOT / "research/catch-finish-history-plan.ko.md"
PLAN_SHA = "e7effcc3e9e5245b674d160f34e7aed422cde333b42d5eef440701236d3eb05b"
PIN = "3c7f2132323ed8b778f7f63034e3028b6262c989231922d04315f9b6c718e802"
ARMS = ("all", "changed", "falling", "target")
DELAYS = prior.DELAYS
PRODUCTS = 963


def sources():
    need(digest(PLAN.read_bytes()) == PLAN_SHA)
    need(prior.PRODUCTS == 24 and prior.run.AGE == 10800)
    raw = Path(__file__).read_bytes()
    marker = f'PIN = "{PIN}"'.encode()
    need(raw.count(marker) == 1)
    previous = prior.sources()
    return {
        "plan": PLAN_SHA,
        "script": digest(raw.replace(marker, b"PIN = " + bytes([34, 34]))),
        "previous_reader": digest(Path(prior.__file__).read_bytes()),
        "modules": previous["modules"],
        "archive": previous["archive"],
        "credit": previous["credit"]
        | {
            "changes": "Grouped first hourly observations in crawl2, products 25 through 987. Anonymous simulation counts.",
        },
        "window": previous["window"],
        "age_seconds": prior.run.AGE,
        "unit": "One seller quote per price check. Batches are estimated, not network requests.",
    }


def products():
    """Stream the pinned source in archive order. Retain one product at a time."""
    source = prior.source
    need(source.digest(source.SOURCE) == source.ZIP_SHA)
    command = [
        "tar",
        "--use-compress-program=pigz -p 1",
        "-xOf",
        source.SOURCE,
        "crawl2.txt",
    ]
    with (
        subprocess.Popen(command, stdout=subprocess.PIPE) as archive,
        archive.stdout as stream,
    ):
        rows = (line.rstrip(b"\r\n").split(b"\t") for line in stream)
        seen = set()
        for key, lines in groupby(rows, key=lambda r: r[0]):
            need(key and key not in seen)
            seen.add(key)
            if len(seen) > prior.PRODUCTS:
                yield prior.hourly(lines)
        need(archive.wait() == 0 and len(seen) == PRODUCTS + prior.PRODUCTS)


def costs():
    return {"prices": 0, "product_visits": 0, "batches_of_8": 0, "width": Counter()}


def report():
    return {
        "population": Counter(),
        "every_slot": {k: costs() for k in ARMS},
        "matched": {
            delay: {
                k: costs()
                | {
                    "unobserved_prices": 0,
                    "unknown_at_check": 0,
                    "additional": 0,
                    "distinct_additional": 0,
                }
                for k in ARMS
            }
            for delay in DELAYS
        },
        "outcomes": {
            delay: Counter(
                review=0, aged=0, missing=0, above=0, unobserved=0, updated_total=0
            )
            for delay in DELAYS
        },
    }


def visit(row, size):
    if not size:
        return
    row["prices"] += size
    row["product_visits"] += 1
    row["batches_of_8"] += (size + 7) // 8
    row["width"][str(size)] += 1


def eligible(times, prices, start, now):
    """Stop at the first interruption even if the amount drops again."""
    if now >= len(times):
        return "unobserved"
    for t in range(start, now + 1):
        if not prices[t]:
            return "missing"
        if prices[t] > prices[0]:
            return "above"
    return "aged" if times[now] - times[start - 1] > 10800 else "review"


def select(totals):
    """No future observations determine which sellers are selected at any slot."""
    first = {}
    by_time = []
    for t in range(1, len(totals[0])):
        live, changed, falling, targets = [], [], [], []
        for i, prices in enumerate(totals):
            if i in first or not prices[t]:
                continue
            live.append(i)
            before, now = prices[t - 1], prices[t]
            if not before or before == now:
                continue
            changed.append(i)
            if now < before:
                falling.append(i)
                if now <= prices[0] < before:
                    first[i] = t
                    targets.append(i)
        by_time.append((live, changed, falling, targets))
    return first, by_time


def block(data, times, totals):
    pop = data["population"]
    pop["blocks"] += 1
    pop["registrations"] += len(totals)
    pop["product_slots"] += len(times) - 1
    pop["seller_slots"] += len(totals) * (len(times) - 1)
    pop["unknown_seller_slots"] += sum(row.count(0) for row in totals)
    first, groups = select(totals)
    pop["claims"] += len(first)
    pop["blocks_with_claims"] += bool(first)
    # Deduplicate by seller inside this block only. Distinct hypothetical leads
    # are never added to reviews from the original set of claims.
    seen = {(delay, arm): set() for delay in DELAYS for arm in ARMS} if first else {}
    for t, candidates in enumerate(groups, 1):
        targets = candidates[-1]
        for arm, sellers in zip(ARMS, candidates, strict=True):
            visit(data["every_slot"][arm], len(sellers))
        if not targets:
            continue
        pop["trigger_groups"] += 1
        pop["simultaneous_groups"] += len(targets) > 1
        for delay, name in enumerate(DELAYS):
            now = t + delay
            outcome = data["outcomes"][name]
            for i in targets:
                status = eligible(times, totals[i], t, now)
                outcome[status] += 1
                if status == "review":
                    outcome["updated_total"] += totals[i][now] != totals[i][t]
            for arm, sellers in zip(ARMS, candidates, strict=True):
                row = data["matched"][name][arm]
                if now >= len(times):
                    row["unobserved_prices"] += len(sellers)
                    continue
                visit(row, len(sellers))
                for i in sellers:
                    prices = totals[i]
                    row["unknown_at_check"] += not prices[now]
                    onset = first.get(i)
                    if (
                        onset
                        and t < onset <= now
                        and eligible(times, prices, onset, now) == "review"
                    ):
                        row["additional"] += 1
                        seen[name, arm].add(i)
    for (name, arm), distinct in seen.items():
        data["matched"][name][arm]["distinct_additional"] += len(distinct)
    return first


def measure():
    data = report()
    data["sources"] = sources()
    pop = data["population"]
    executable = prior.capture({})
    for slots in products():
        before = pop["claims"]
        for stop, group in groupby(prior.watches(slots), key=lambda w: w[2]):
            watches = list(group)
            times = watches[0][0]
            need(all(w[0] == times for w in watches))
            totals = [
                [sum(pair) if pair else 0 for pair in rows] for _, rows, _ in watches
            ]
            first = block(data, times, totals)
            # Every seller with a first claim goes through the pinned executable.
            for i in first:
                prior.exercise(executable, times, watches[i][1], stop)
        wins = pop["claims"] - before
        pop["products"] += 1
        pop["products_with_claims"] += wins > 0
        pop["maximum_one_product"] = max(pop["maximum_one_product"], wins)
    data["ring_recheck"] = executable["recheck"]
    need(
        executable["population"]["registrations"]
        == executable["population"]["claims"]
        == pop["claims"]
    )
    return check(data)


def control():
    # Two sellers cross together, one falls short of crossing, one is stable,
    # one loses its quote. The earlier broad visit can find seller 3 at t+1.
    d = report()
    first = block(
        d,
        [1, 3601, 7201, 10801, 14402],
        [
            [100, 120, 99, 98, 97],
            [100, 110, 90, 105, 95],
            [100, 125, 118, 92, 91],
            [100, 100, 100, 100, 100],
            [100, 110, 0, 90, 80],
        ],
    )
    need(first == {0: 2, 1: 2, 2: 3})
    now = d["matched"]["immediate"]
    need([now[k]["prices"] for k in ARMS] == [7, 4, 4, 3])
    need([now[k]["product_visits"] for k in ARMS] == [2] * 4)
    need(
        [d["matched"]["one_slot"][k]["distinct_additional"] for k in ARMS]
        == [1, 1, 1, 0]
    )
    need(d["outcomes"]["two_slots"]["aged"] == 1)
    need(d["outcomes"]["two_slots"]["above"] == 1)
    need(d["outcomes"]["two_slots"]["unobserved"] == 1)
    row = costs()
    for n in (0, 1, 8, 9, 17):
        visit(row, n)
    need((row["prices"], row["batches_of_8"], row["product_visits"]) == (35, 7, 4))


def verify_costs(row):
    width = {int(k): v for k, v in row["width"].items()}
    need(all(type(v) is int and v > 0 and k > 0 for k, v in width.items()))
    need(row["prices"] == sum(k * v for k, v in width.items()))
    need(row["product_visits"] == sum(width.values()))
    need(row["batches_of_8"] == sum(((k + 7) // 8) * v for k, v in width.items()))


def nested(group, fields):
    exact(sorted(group), sorted(ARMS))
    for arm in ARMS:
        verify_costs(group[arm])
    for name in fields:
        values = [group[arm][name] for arm in ARMS]
        need(values == sorted(values, reverse=True) and values[-1] >= 0)


def check(data):
    control()
    exact(sources(), data["sources"])
    p = data["population"]
    need(all(type(n) is int and n >= 0 for n in p.values()))
    n, groups = p["claims"], p["trigger_groups"]
    need(p["products"] == PRODUCTS and 0 < p["products_with_claims"] <= PRODUCTS)
    need(
        p["maximum_one_product"]
        <= n
        <= p["products_with_claims"] * p["maximum_one_product"]
    )
    need(0 < p["blocks_with_claims"] <= groups <= p["product_slots"] <= 7 * p["blocks"])
    need(p["blocks_with_claims"] <= p["blocks"] <= p["registrations"])
    need(groups <= n <= p["registrations"])
    need(
        p["unknown_seller_slots"] + data["every_slot"]["all"]["prices"]
        <= p["seller_slots"]
        <= 7 * p["registrations"]
    )
    costs_only = ("prices", "batches_of_8", "product_visits")
    every = data["every_slot"]
    nested(every, costs_only)
    need(every["all"]["product_visits"] <= p["product_slots"])
    need(every["target"]["prices"] == n)
    need(every["target"]["product_visits"] == groups)
    need(p["simultaneous_groups"] == groups - every["target"]["width"].get("1", 0))
    for label in ("matched", "outcomes", "ring_recheck"):
        exact(sorted(data[label]), sorted(DELAYS))
    previous = n
    for name in DELAYS:
        group = data["matched"][name]
        out = data["outcomes"][name]
        actual = data["ring_recheck"][name]
        need(all(type(v) is int and v >= 0 for v in out.values()))
        exact(out, {k: actual[k] for k in out})
        need(
            out["review"]
            + out["missing"]
            + out["above"]
            + out["aged"]
            + out["unobserved"]
            == n
        )
        need(out["updated_total"] <= out["review"] <= previous)
        previous = out["review"]
        need(actual["reads"] == group["target"]["prices"] == n - out["unobserved"])
        nested(
            group,
            (*costs_only, "distinct_additional", "additional", "unknown_at_check"),
        )
        for arm in ARMS:
            row = group[arm]
            base = data["matched"]["immediate"][arm]
            need(row["prices"] + row["unobserved_prices"] == base["prices"])
            need(row["product_visits"] == group["target"]["product_visits"] <= groups)
            need(
                row["unknown_at_check"] + row["additional"] + out["review"]
                <= row["prices"]
            )
            need(row["distinct_additional"] <= min(n, row["additional"]))
            need(row["prices"] <= every[arm]["prices"])
            if arm == "target" or name == "immediate":
                need(row["additional"] == 0)
            if name == "immediate":
                need(row["unknown_at_check"] == row["unobserved_prices"] == 0)
    need(data["outcomes"]["immediate"]["review"] == n)
    need(data["outcomes"]["one_slot"]["aged"] == 0)
    return data


def read():
    raw = FILE.read_bytes()
    data = json.loads(raw, object_pairs_hook=unique)
    need(digest(raw) == PIN and canonical(data) == raw)
    return check(data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--measure", action="store_true")
    mode.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.measure:
        report_data = measure()
        with FILE.open("xb") as out:
            out.write(canonical(report_data))
        print(digest(FILE.read_bytes()))
    else:
        report_data = read()
        if args.replay:
            exact(report_data, measure())
    print(canonical(report_data["population"]).decode().strip())
    for name, group in (
        ("every_slot", report_data["every_slot"]),
        *report_data["matched"].items(),
    ):
        print(
            name,
            [
                (
                    key,
                    group[key]["prices"],
                    group[key]["batches_of_8"],
                    group[key]["product_visits"],
                )
                for key in ARMS
            ],
        )
