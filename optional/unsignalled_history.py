"""Offline fixed-clock replay of public prices, modelled shipping and personal checks."""

import argparse
import csv
import gzip
import hashlib
import json
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

from optional import lead_history as lead
from optional import parcel_history as parcel

REPORT = lead.REPORT.with_name("unsignalled-history.json")
EXTRA = REPORT.with_name("unsignalled-history-coverage.json")
FREIGHT = REPORT.with_name("unsignalled-history-freight.json")
MONTHS = ("2019-Oct", "2019-Nov", "2019-Dec", "2020-Jan", "2020-Feb")
N = 17 * 4
POLICIES = (
    "unit",
    "drop",
    "fixed",
    "exact",
    "rule",
    "lag",
    "lag_fee",
    "rank",
    "repair",
)
POLICY_PAIRS = (
    ("unit", "exact"),
    ("fixed", "exact"),
    ("unit", "lag"),
    ("lag", "rank"),
    ("lag", "repair"),
    ("unit", "repair"),
)


def require(ok):
    if not ok:
        raise ValueError("Inconsistent timing comparison")


def freight(price):
    return 250 if 0 < price < 2000 else 0


def amount(price, discount):
    return price + max(0, freight(price) - discount)


def merge(row, key, price):
    row[key] = price if row.get(key, price) == price else 0


def read_panel(root, month):
    path = root / (month + ".csv.gz")
    with path.open("rb") as raw:
        require(
            hashlib.file_digest(raw, "sha256").hexdigest() == lead.board.MONTHS[month]
        )
    seen = defaultdict(dict)
    daily = [{} for _ in range(10)]
    slots = [{} for _ in range(N + 1)]
    with gzip.open(path, "rt", newline="") as raw:
        rows = csv.reader(raw)
        require(next(rows) == lead.pool.HEADER.split(","))
        for stamp, event, item, _, _, _, value, owner, _ in rows:
            d = int(stamp[8:10])
            if d > 27 or event != "view" and not (d <= 10 and event == "purchase"):
                continue
            key = int(item)
            if d <= 10:
                ledger = seen[int(owner)]
                ledger[key] = ledger.get(key, 0) | (
                    1024 if event == "purchase" else 1 << (d - 1)
                )
            if event == "view":
                price = lead.pool.cents(value)
                if d <= 10:
                    merge(daily[d - 1], key, price)
                if d >= 10:
                    t = (d - 11) * 4 + int(stamp[11:13]) // 6 + 1
                    if t >= 0:
                        merge(slots[t], key, price)
    paths = {}
    users = Counter()
    totals = Counter()
    for owner, items in seen.items():
        basket = []
        for key, bits in sorted(items.items()):
            if bits >= 1024 or bits.bit_count() < 2:
                continue
            base = daily[bits.bit_length() - 1][key]
            if not base:
                continue
            cap = amount(base, False) * 95 // 100
            if 0 < amount(daily[9].get(key, 0), False) <= cap:
                totals["already"] += 1
                continue
            if key not in paths:
                paths[key] = tuple(slot.get(key, 0) for slot in slots)
            selected = lead.pool.assignment("unsignalled-products", key)[0] < 5
            basket.append((base, cap, paths[key], selected))
        if basket:
            phase = lead.pool.assignment("unsignalled", owner)[1]
            totals["people"] += 1
            totals["pairs"] += len(basket)
            totals["known"] += sum(N - row[2][1:].count(0) for row in basket)
            if any(any(0 < p <= cap for p in line) for _, cap, line, _ in basket):
                users[phase, tuple(basket)] += 1
            else:
                totals[f"empty_{phase}"] += 1
    return totals, users


def classify(values, cap):
    start = next((t for t in range(1, len(values)) if 0 < values[t] <= cap), None)
    if start is None:
        return None
    end = start + 1
    while end < len(values) and 0 < values[end] <= cap:
        end += 1
    return start, end


def features(basket, free, limited=False):
    series = []
    for base, cap, line, selected in basket:
        dates = free if not limited or selected else [0] * len(line)
        totals = tuple(amount(p, day) for p, day in zip(line, dates, strict=True))
        series.append((base, cap, line, totals, classify(totals, cap), dates))
    return series


def quotes(base, cap, p, total, prev, old, free):
    """No future sample or buyer outcome is available to a public reader."""
    fixed = amount(p, False)
    prior_shipping = old - prev
    rule = p + (max(0, 250 - free) if 0 < p < 2000 else 0)
    fallback = p + prior_shipping if prev else fixed
    # Lower is better, zero/unknown is explicitly suppressed.
    return (
        p,
        p if p * 100 <= base * 95 else 0,
        fixed,
        total,
        rule,
        old,
        p + prior_shipping if p and prev else 0,
        p if not 0 < old <= cap else p - cap * 2,
        fallback if p else 0,
    )


def observe(series, times, budget):
    """Run all policies on the same checks. A public hint never grants success."""
    checks = [0] * len(POLICIES)
    found = [{} for _ in POLICIES]
    for t in times:
        if budget == "one" and all(checks):
            break
        candidates = [[] for _ in POLICIES]
        for item, (base, cap, line, totals, _, dates) in enumerate(series):
            p, old = line[t], totals[t - 1]
            if not (0 < p <= cap or 0 < old <= cap):
                continue
            scores = quotes(base, cap, p, totals[t], line[t - 1], old, dates[t])
            for i, score in enumerate(scores):
                if budget == "one" and checks[i] or item in found[i]:
                    continue
                if i == 7:
                    if not 0 < p <= cap:
                        continue
                elif not 0 < score <= cap:
                    continue
                candidates[i].append((score / cap, item))
        for i, queue in enumerate(candidates):
            if not queue:
                continue
            picks = queue if budget == "all" else [min(queue)]
            for _, item in picks:
                checks[i] += 1
                _, cap, _, totals, window, _ = series[item]
                if 0 < totals[t] <= cap:
                    found[i][item] = t < window[1]
    return checks, found


def variants():
    configs = {}
    for day in range(-1, 7):
        configs["fixed" if day == -1 else ("main" if day == 6 else f"weekday{day}")] = (
            day,
            4,
            None,
            "one",
        )
    for i in range(4):
        configs[f"phase{i}"] = (6, 4, i, "one")
    for stride in (1, 8):
        configs[f"every{stride}"] = (6, stride, None, "one")
    for budget in ("visit", "all"):
        configs[budget] = (6, 4, None, budget)
    return configs


def evaluate(
    people, users, weekday, free_day, stride, force, budget, discount=250, limited=False
):
    free = [
        discount if (weekday + (t - 1) // 4) % 7 == free_day else 0
        for t in range(N + 1)
    ]
    h = Counter(people=people["people"], pairs=people["pairs"], known=people["known"])
    scores = {k: Counter() for k in POLICIES}
    pairs = {a + "_" + b: Counter() for a, b in POLICY_PAIRS}
    schedules = [
        range(1 + (phase % stride if force is None else force), N + 1, stride)
        for phase in range(8)
    ]
    h["visits"] = sum(people[f"empty_{i}"] * len(ts) for i, ts in enumerate(schedules))
    for (phase, basket), n in users.items():
        times = schedules[phase]
        h["visits"] += len(times) * n
        series = features(basket, free, limited)
        available = 0
        for base, cap, line, totals, window, _ in series:
            if not window:
                continue
            start, stop = window
            h["first"] += n
            h["short"] += (stop == start + 1) * n
            h["missing_after"] += (stop <= N and not totals[stop]) * n
            h["shipping_only"] += (amount(line[start], False) > cap) * n
            t = (
                times.start
                + max(0, (start - times.start + stride - 1) // stride) * stride
            )
            if t < stop:
                available += 1
                h["reachable"] += n
                h["old_missing"] += (not line[t - 1]) * n
        h["reachable_people"] += bool(available) * n
        h["multiple_reachable"] += (available > 1) * n
        checks, hits = observe(series, times, budget)
        initial = []
        for method, c, seen in zip(POLICIES, checks, hits, strict=True):
            row = scores[method]
            successes = {k for k, first in seen.items() if first}
            initial.append(successes)
            row["checks"] += n * c
            row["ever"] += n * len(seen)
            row["first"] += n * len(successes)
            row["people"] += n * bool(successes)
        for a, b in POLICY_PAIRS:
            left = initial[POLICIES.index(a)]
            right = initial[POLICIES.index(b)]
            row = pairs[a + "_" + b]
            row["add"] += len(right - left) * n
            row["lost"] += len(left - right) * n
    return {"counts": h, "policies": scores, "changes": pairs}


def extra():
    return {
        "five_percent": (6, 4, None, "one", 250, True),
        "five_visit": (6, 4, None, "visit", 250, True),
        "small": (6, 4, None, "one", 50, False),
        "small_visit": (6, 4, None, "visit", 50, False),
        "fixed_visit": (-1, 4, None, "visit", 250, False),
    }


def run(root, config=None):
    config = variants() if config is None else config
    records = {}
    for i, month in enumerate(MONTHS):
        people, users = read_panel(root, month)
        start = date(2019 + i // 3, (i + 9) % 12 + 1, 11).weekday()
        tests = {
            name: evaluate(people, users, start, *settings)
            for name, settings in config.items()
        }
        records[month] = tests
        print(month, next(iter(tests.values()))["counts"], flush=True)
    return records


def matches(sales):
    groups = defaultdict(list)
    for row in sales:
        groups[row.key, row.at.date(), row.price].append(row)
    result = []
    for rows in groups.values():
        stamps = Counter(row.at for row in rows)
        unique = sorted(
            (row for row in rows if stamps[row.at] == 1), key=lambda item: item.at
        )
        result.extend(zip(unique[::2], unique[1::2]))
    return result


def shipping(pairs):
    cells = {str(limit): Counter() for limit in parcel.BUDGETS}
    history = Counter()
    for before, now in pairs:
        history["pairs"] += 1
        history["different"] += before.freight != now.freight
        history["sum_gap"] += abs(before.freight - now.freight)
        for limit in parcel.BUDGETS:
            cap = limit * 100
            actual = now.total <= cap
            row = cells[str(limit)]
            row["actual"] += actual
            row["unit"] += now.price <= cap
            row["copied"] += before.total <= cap
            row["wrong_yes"] += before.total <= cap < now.total
            row["wrong_no"] += now.total <= cap < before.total
    return {"counts": history, "budgets": cells}


def olist(root):
    rows, audit = parcel.join(*(parcel.rows(root, name) for name in parcel.SHA))
    require(audit["single"] == 86843)
    pairs = matches(rows)
    paid = [(a, b) for a, b in pairs if a.total == a.payment and b.total == b.payment]
    near = [(a, b) for a, b in pairs if (b.at - a.at).total_seconds() <= 6 * 3600]
    return {"all": shipping(pairs), "paid": shipping(paid), "within6h": shipping(near)}


def combined(records, name, exclude=()):
    out = {
        "counts": Counter(),
        "policies": defaultdict(Counter),
        "changes": defaultdict(Counter),
    }
    for month, all_runs in records.items():
        if month in exclude:
            continue
        current = all_runs[name]
        out["counts"].update(current["counts"])
        for section in ("policies", "changes"):
            for label, values in current[section].items():
                out[section][label].update(values)
    return out


def numbers(row):
    require(all(type(i) is int and i >= 0 for i in row.values()))


def validate_trial(record, budget):
    require(set(record) == {"counts", "policies", "changes"})
    h = record["counts"]
    numbers(h)
    require(
        h["multiple_reachable"] <= h["reachable_people"] <= h["people"] <= h["pairs"]
    )
    require(h["reachable_people"] + h["multiple_reachable"] <= h["reachable"])
    require(h["old_missing"] <= h["reachable"] <= h["first"] <= h["pairs"])
    require(max(h["short"], h["shipping_only"], h["missing_after"]) <= h["first"])
    require(h["first"] <= h["known"] <= h["pairs"] * N)
    scores = record["policies"]
    require(set(scores) == set(POLICIES) and scores["rule"] == scores["exact"])
    for name, row in scores.items():
        numbers(row)
        require(set(row) == {"checks", "first", "ever", "people"})
        require(row["people"] <= min(row["first"], h["reachable_people"]))
        require(
            row["first"] <= min(row["ever"], h["reachable"])
            and row["ever"] <= h["first"]
        )
        require(row["ever"] <= row["checks"] <= N * h["pairs"])
        if name in ("exact", "fixed"):
            require(row["checks"] == row["ever"])
        if budget == "one":
            require(row["checks"] <= h["people"] and row["people"] == row["first"])
        if budget == "visit":
            require(row["checks"] <= h["visits"])
        if budget == "all" and name in ("exact", "unit", "rank"):
            require(
                row["first"] == h["reachable"]
                and row["ever"] == scores["exact"]["ever"]
            )
    require(set(record["changes"]) == {a + "_" + b for a, b in POLICY_PAIRS})
    for a, b in POLICY_PAIRS:
        pair = record["changes"][a + "_" + b]
        numbers(pair)
        before, after = scores[a]["first"], scores[b]["first"]
        require(before + pair["add"] == after + pair["lost"] <= h["reachable"])
        require(pair["add"] <= after and pair["lost"] <= before)


def validate_panel(data, config):
    prior = json.loads(lead.REPORT.read_bytes())
    require(set(data) == set(MONTHS))
    for month, tests in data.items():
        reference = prior[month]["runs"]["main"]["counts"]
        require(set(tests) == set(config))
        for name, trial in tests.items():
            weekday, stride, _, budget, *_ = config[name]
            validate_trial(trial, budget)
            h = trial["counts"]
            require(
                h["people"] == reference["people"]
                and h["pairs"] == reference["enrolled"]
            )
            require(
                N // stride * h["people"]
                <= h["visits"]
                <= ((N + stride - 1) // stride) * h["people"]
            )
            if weekday < 0:
                require(h["shipping_only"] == 0)
                require(trial["policies"]["exact"] == trial["policies"]["fixed"])
        if "main" in tests:
            baseline = tests["main"]["counts"]
            require(baseline == tests["all"]["counts"] == tests["visit"]["counts"])
            for trial in tests.values():
                require(trial["counts"]["known"] == baseline["known"])
            for name in ("every1", "every8", *(f"phase{i}" for i in range(4))):
                for key in ("first", "shipping_only", "short", "missing_after"):
                    require(tests[name]["counts"][key] == baseline[key])
            require(tests["every1"]["counts"]["reachable"] == baseline["first"])
            require(tests["every8"]["counts"]["reachable"] <= baseline["reachable"])
        else:
            for a, b in (("five_percent", "five_visit"), ("small", "small_visit")):
                require(tests[a]["counts"] == tests[b]["counts"])


def validate_freight(data):
    require(set(data) == {"all", "paid", "within6h"})
    for sample in data.values():
        h = sample["counts"]
        numbers(h)
        require(h["different"] <= h["pairs"] <= data["all"]["counts"]["pairs"])
        require(h["sum_gap"] >= h["different"])
        require(set(sample["budgets"]) == set(map(str, parcel.BUDGETS)))
        previous = Counter()
        for cap in parcel.BUDGETS:
            row = sample["budgets"][str(cap)]
            numbers(row)
            require(
                row["wrong_no"] + row["copied"]
                == row["wrong_yes"] + row["actual"]
                <= row["unit"]
                <= h["pairs"]
            )
            require(row["wrong_yes"] + row["wrong_no"] <= h["different"])
            require(
                row["wrong_no"] <= row["actual"] and row["wrong_yes"] <= row["copied"]
            )
            require(
                all(row[key] >= previous[key] for key in ("actual", "unit", "copied"))
            )
            previous = row


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--cosmetics", type=Path)
    cli.add_argument("--olist", type=Path)
    args = cli.parse_args()
    data = json.loads(REPORT.read_bytes())
    supplemental = json.loads(EXTRA.read_bytes())
    shipments = json.loads(FREIGHT.read_bytes())
    validate_panel(data, variants())
    validate_panel(supplemental, extra())
    validate_freight(shipments)
    merged = {m: data[m] | supplemental[m] for m in MONTHS}
    if args.cosmetics:
        require(merged == run(args.cosmetics, variants() | extra()))
    if args.olist:
        require(shipments == olist(args.olist))
    print("First observable segments", *POLICIES)
    for label in variants() | extra():
        scores = combined(merged, label)["policies"]
        print(label, *(scores[k]["first"] for k in POLICIES))


if __name__ == "__main__":
    main()
