"""Replay opportunities in the first-seen December notices, without network access."""

import argparse
import json
import re
from collections import Counter, defaultdict
from datetime import timedelta
from pathlib import Path
from typing import NamedTuple

from . import shift_history as h
from . import shift_history_detail as detail

OUT = h.OUT.with_name("nativehistory.json")
PERIODS = (1, 2, 3, 7)
DAY = timedelta(days=1)


class Capture(detail.Capture):
    @staticmethod
    def decode(raw):
        rates = defaultdict(set)
        for (code, _, _, minimum, _, _), price in h.a.h.prices(raw).items():
            if re.fullmatch(r"1(?:[.]0+)?", minimum):
                rates[code].add(price)
        return {sku: next(iter(v)) for sku, v in rates.items() if len(v) == 1}


class Panel(NamedTuple):
    branches: set
    events: dict
    prices: dict


def panel(day, offers, units):
    events = defaultdict(set)
    prices = defaultdict(set)
    for key, offer in offers.items():
        if offer.end <= day:
            continue
        for sku, price in units[key].items():
            product = (key[:2], sku)
            events[product, offer.start].add((key[2], offer, price))
            if offer.start <= day:
                prices[product].add(price)
    return Panel({k[:2] for k in offers}, dict(events), dict(prices))


def load(folder, seller):
    base = h.verify(json.loads(h.OUT.read_bytes()))["sellers"][seller]["files"]
    data = {}
    for v in h.VERSIONS:
        filename = f"{seller}-{v}.csv"
        units = Capture()
        day, offers, audit = h.read(folder / filename, units)
        h.require(audit["sha256"] == base[filename]["sha256"])
        data[day] = panel(day, offers, units)
    h.require(list(data) == sorted(data))
    return data


def arrivals(data):
    """Emit every new key exactly once, using only the prefix up to this day."""
    seen, known, previous = set(), set(), None
    for day, snapshot in data.items():
        if previous is not None:
            for key in snapshot.events.keys() - seen:
                product, start = key
                h.require(start <= day)
                yield day, key, product in known, previous
        seen.update(snapshot.events)
        known.update(product for product, _ in snapshot.events)
        previous = snapshot


def outcome(data, day, key):
    """Each result is relative to the original notice, never a revised deadline."""
    initial = data[day].events[key]
    branch = key[0][0]
    prices = {price for _, _, price in initial}
    shared = set(initial)
    result = []
    contiguous = True
    for offset in range((max(data) - day).days + 1):
        record = data.get(day + offset * DAY)
        if record is None or branch not in record.branches:
            result.append("branch_gap" if record else "panel_gap")
            shared.clear()
            contiguous = False
            continue
        entries = record.events.get(key, set())
        shared.intersection_update(entries)
        if not entries:
            contiguous = False
            result.append("absent")
        elif shared:
            result.append("continuous")
        elif initial & entries:
            result.append("exact" if contiguous else "returned")
        elif any(price in prices for _, _, price in entries):
            result.append("price")
        else:
            result.append("different_price")
    return result


def score(rows, lag):
    """A missing date or branch is unresolved. The original record can still expire."""
    c = Counter()
    for r in rows:
        wait = lag(r)
        c["events"] += 1
        c["same_day"] += int(wait == 0)
        c["within_first_end"] += int(wait < r["left"])
        c["within_last_end"] += int(wait < r["right"])
        if wait >= len(r["trace"]):
            c["no_followup"] += 1
            continue
        state = r["trace"][wait]
        if state in ("branch_gap", "panel_gap"):
            c[state] += 1
            continue
        c["observed"] += 1
        if state == "absent":
            c["absent"] += 1
            continue
        c["same_key"] += 1
        c["same_price"] += int(state != "different_price")
        c["exact"] += int(state in ("continuous", "exact", "returned"))
        c["continuous"] += int(state == "continuous")
    return dict(c)


def events(data):
    first = min(data)
    registered = data[first].prices
    for day, key, known, previous in arrivals(data):
        product, start = key
        branch = product[0]
        terms = data[day].events[key]
        left = [(offer.end - day).days for _, offer, _ in terms]
        prior = registered.get(product, set())
        now = data[day].prices[product]
        if start <= first:
            at_start = "before_or_at_registration"
        elif start == day:
            at_start = "same_day"
        elif start not in data:
            at_start = "missing_day"
        elif branch not in data[start].branches:
            at_start = "missing_branch"
        else:
            at_start = "not_seen"
        yield {
            "day": (day - first).days,
            "branch": branch,
            "sku": product,
            "age": (day - start).days,
            "start_after_registration": start > first,
            "at_start": at_start,
            "left": min(left),
            "right": max(left),
            "known": known,
            "previous_branch": branch in previous.branches,
            "previous_product": product in previous.prices,
            "initial": bool(prior),
            "conflict": len(now) > 1,
            "lower": len(prior) == len(now) == 1 and min(now) < min(prior),
            "trace": outcome(data, day, key),
        }


def summary(rows):
    return {
        "events": len(rows),
        "products": len({r["sku"] for r in rows}),
        "flags": {
            k: sum(r[k] for r in rows)
            for k in (
                "known",
                "previous_branch",
                "previous_product",
                "initial",
                "conflict",
                "lower",
                "start_after_registration",
            )
        },
        "same_day_start": sum(r["age"] == 0 for r in rows),
        "at_start": dict(Counter(r["at_start"] for r in rows)),
        "age_days": dict(Counter(str(r["age"]) for r in rows)),
        "remaining_days": dict(Counter(str(r["left"]) for r in rows)),
        "end_disagreement": sum(r["left"] != r["right"] for r in rows),
        "available_later_exact_days": dict(
            Counter(
                str(
                    sum(
                        s in ("continuous", "exact", "returned") for s in r["trace"][1:]
                    )
                )
                for r in rows
            )
        ),
        "continuous_later_days": dict(
            Counter(str(r["trace"].count("continuous") - 1) for r in rows)
        ),
        "after": {str(n): score(rows, lambda r, n=n: n) for n in PERIODS},
        "calendar": {
            str(n): [
                score(rows, lambda r, p=p, n=n: (p - r["day"]) % n) for p in range(n)
            ]
            for n in PERIODS
        },
    }


def records(data, registered):
    """Can a private fixed threshold be tested using only new unambiguous lows?

    Count the entire stream without feedback, even after a watch would match.
    """
    minimum = registered.copy()
    last_single = registered.copy()
    series = defaultdict(list)
    costs = Counter()
    prev = data[min(data)].prices
    for day, panel_data in data.items():
        if day == min(data):
            continue
        for product in registered.keys() & panel_data.prices.keys():
            amounts = panel_data.prices[product]
            costs["present"] += 1
            costs["changed"] += int(prev.get(product) != amounts)
            if len(amounts) != 1:
                continue
            amount = min(amounts)
            costs["single"] += 1
            costs["changed_since_last_single"] += int(amount != last_single[product])
            last_single[product] = amount
            low = amount < minimum[product]
            if low:
                costs["new_minimum"] += 1
                minimum[product] = amount
            series[product].append((day, amount, low))
        prev = panel_data.prices

    thresholds = {}
    for pct in (0, 1, 5, 10, 20, 50):
        trial = Counter()
        for product, history in series.items():
            old = registered[product]
            days = [
                d
                for d, amount, _ in history
                if amount < old and amount * 100 <= (100 - pct) * old
            ]
            lows = [
                d
                for d, amount, record in history
                if record and amount * 100 <= (100 - pct) * old
            ]
            h.require(days[:1] == lows[:1])
            trial["matches"] += bool(days)
            trial["another_single_day"] += len(days) > 1
            trial["another_lower_record"] += len(lows) > 1
        thresholds[str(pct)] = dict(trial)
    return {"all_days": dict(costs), "thresholds": thresholds}


def watch(data):
    """Register once, before seeing which products change. Count one hit per product."""
    initial = min(data)
    watches = {k: min(v) for k, v in data[initial].prices.items() if len(v) == 1}
    days, first_seen = {}, {}
    reasons, weight = Counter(), Counter()
    candidates = Counter()
    first_offer, any_new, refreshed, triggered = set(), set(), set(), set()
    previous = data[initial].prices
    seen = set(data[initial].events)
    first_conditions = {}
    for day, view in data.items():
        if day == initial:
            continue
        hits = {
            k
            for k, rates in view.prices.items()
            if k in watches and len(rates) == 1 and min(rates) < watches[k]
        }
        index = (day - initial).days
        # Count hypothetical work before the local first match, not actual requests.
        open_products = watches.keys() - first_seen.keys()
        present = open_products & view.prices.keys()
        changes = {k for k in present if previous.get(k) != view.prices[k]}
        candidates["registered_days"] += len(open_products)
        candidates["present"] += len(present)
        candidates["changed"] += len(changes)
        candidates["changed_single"] += sum(len(view.prices[k]) == 1 for k in changes)
        candidates["reappeared"] += sum(k not in previous for k in changes)
        candidates["lower"] += len(hits & open_products)
        # Under this exact rule a first match must differ from yesterday's set.
        h.require((hits & open_products) <= changes)
        hit_offers = defaultdict(set)
        for product, start in view.events:
            if start <= day and product in hits:
                hit_offers[product].add((product, start))
            if (product, start) not in seen and product in watches:
                first_conditions[product, start] = len(view.prices.get(product, set()))
        for product in hits:
            fresh = hit_offers[product] - seen
            if fresh:
                any_new.add(product)
            if previous.get(product) != view.prices[product]:
                refreshed.add(product)
            if product not in first_seen:
                first_seen[product] = index
                weight[str(index)] += 1
                if fresh:
                    reasons["new_key"] += 1
                    first_offer.add(product)
                elif any(first_conditions.get(k, 0) > 1 for k in hit_offers[product]):
                    reasons["prior_conflict"] += 1
                else:
                    reasons["already_seen"] += 1
                if any(start > initial for _, start in hit_offers[product]):
                    triggered.add(product)
        days[index] = hits
        seen.update(view.events)
        previous = view.prices

    def trial(n, p):
        times = [d for d in days if d % n == p]
        detected = {}
        for d in times:
            for k in days[d]:
                detected.setdefault(k, d)
        delays = [t - first_seen[k] for k, t in detected.items()]
        return {
            "observed_days": len(times),
            "detected": len(detected),
            "at_first": delays.count(0),
            "days_later_total": sum(delays),
        }

    h.require(first_offer <= any_new <= refreshed == set(first_seen))
    return {
        "registered": len(watches),
        "without_stop": records(data, watches),
        "candidate_product_days": dict(candidates),
        "initial_conflict": len(data[initial].prices) - len(watches),
        "ever_lower": len(first_seen),
        "first_lower_reasons": dict(reasons),
        "first_lower_day": dict(weight),
        "only_new_keys": len(any_new),
        "price_set_changes": len(refreshed),
        "first_lower_start_after_registration": len(triggered),
        "single_observed_day": {str(d): len(v) for d, v in days.items()},
        "periods": {str(n): [trial(n, i) for i in range(n)] for n in PERIODS},
    }


def run(folder):
    results = {}
    all_rows = []
    for seller in h.SELLERS:
        data = load(folder, seller)
        rows = list(events(data))
        all_rows.extend(rows)
        branches = sorted(set().union(*(v.branches for v in data.values())))
        locations = []
        for branch in branches:
            items = [r for r in rows if r["branch"] == branch]
            locations.append(
                {
                    "seen_days": sum(branch in v.branches for v in data.values()),
                    "events": len(items),
                    "known": sum(r["known"] for r in items),
                    "lower": sum(r["lower"] for r in items),
                    "after": {str(n): score(items, lambda r, n=n: n) for n in PERIODS},
                }
            )
        results[seller] = {
            "all": summary(rows),
            "registered": watch(data),
            "last_week": watch(
                {d: v for d, v in data.items() if (max(data) - d).days <= 7}
            ),
            "dates": [str(d) for d in data],
            "branches": locations,
            "by_day": {
                str(d): sum(r["day"] == (d - min(data)).days for r in rows)
                for d in data
            },
        }
    return {
        "sellers": results,
        "all": summary(all_rows),
        "previously_seen": summary([r for r in all_rows if r["known"]]),
        "same_day": summary([r for r in all_rows if r["age"] == 0]),
        "lower": summary([r for r in all_rows if r["lower"]]),
        "seven_day_followup": summary([r for r in all_rows if len(r["trace"]) > 7]),
    }


def check_cell(cell, n):
    x = Counter(cell)
    h.require(all(type(v) is int and 0 <= v <= n for v in x.values()))
    h.require(
        x["events"]
        == n
        == x["observed"] + x["no_followup"] + x["panel_gap"] + x["branch_gap"]
    )
    h.require(x["observed"] == x["absent"] + x["same_key"])
    h.require(x["continuous"] <= x["exact"] <= x["same_price"] <= x["same_key"])
    h.require(x["same_day"] <= x["continuous"])
    h.require(x["within_first_end"] <= x["within_last_end"])


def check_summary(v):
    n = v["events"]
    h.require(0 <= v["products"] <= n)
    h.require(v["same_day_start"] == v["age_days"].get("0", 0))
    h.require(v["flags"]["lower"] <= v["flags"]["initial"] <= v["flags"]["known"] <= n)
    for key in (
        "at_start",
        "age_days",
        "remaining_days",
        "continuous_later_days",
        "available_later_exact_days",
    ):
        h.require(sum(v[key].values()) == n)
    for period in PERIODS:
        lag = v["after"][str(period)]
        check_cell(lag, n)
        h.require(
            lag["within_first_end"]
            == sum(q for d, q in v["remaining_days"].items() if int(d) > period)
        )
        h.require(
            lag.get("continuous", 0)
            == sum(q for d, q in v["continuous_later_days"].items() if int(d) >= period)
        )
        grid = v["calendar"][str(period)]
        h.require(len(grid) == period and sum(c["same_day"] for c in grid) == n)
        for cell in grid:
            check_cell(cell, n)


def verify(output):
    old = detail.verify(json.loads(detail.OUT.read_bytes()))
    h.require(output["sellers"].keys() == old.keys())
    for seller, report in output["sellers"].items():
        panel = old[seller]["main"]
        v = report["all"]
        check_summary(v)
        previous = sum(
            (
                Counter(y["stats"])
                for name, y in panel["items"].items()
                if name.startswith("new_")
            ),
            Counter(),
        )
        h.require(v["events"] == previous["events"] == sum(report["by_day"].values()))
        h.require(v["flags"]["known"] == previous["product_known"])
        h.require(v["flags"]["previous_branch"] == previous["no_prior_schedule"])
        h.require(v["after"]["1"]["same_key"] == previous["next_same"])
        h.require(report["dates"] == panel["dates"])
        for loc in report["branches"]:
            for cell in loc["after"].values():
                check_cell(cell, loc["events"])
        for delay, cell in v["after"].items():
            h.require(
                sum((Counter(z["after"][delay]) for z in report["branches"]), Counter())
                == Counter(cell)
            )
        for label in ("registered", "last_week"):
            cohort = report[label]
            matched = cohort["ever_lower"]
            h.require(
                sum(cohort["first_lower_reasons"].values())
                == sum(cohort["first_lower_day"].values())
                == matched
            )
            h.require(
                cohort["only_new_keys"]
                <= matched
                == cohort["price_set_changes"]
                <= cohort["registered"]
            )
            h.require(cohort["periods"]["1"][0]["at_first"] == matched)
            cost = cohort["candidate_product_days"]
            h.require(
                cost["registered_days"]
                >= cost["present"]
                >= cost["changed"]
                >= cost["changed_single"]
                >= cost["lower"]
                == matched
            )
            h.require(0 <= cost["reappeared"] <= cost["changed"])
            stream = cohort["without_stop"]
            counts = stream["all_days"]
            h.require(
                counts["present"]
                >= counts["single"]
                >= counts["changed_since_last_single"]
                >= counts["new_minimum"]
                >= matched
            )
            h.require(counts["present"] >= counts["changed"] >= counts["new_minimum"])
            previous = matched
            for pct in ("0", "1", "5", "10", "20", "50"):
                trial = stream["thresholds"][pct]
                h.require(
                    previous
                    >= trial["matches"]
                    >= trial["another_single_day"]
                    >= trial["another_lower_record"]
                    >= 0
                )
                previous = trial["matches"]
            h.require(stream["thresholds"]["0"]["matches"] == matched)
            for period in PERIODS:
                grid = cohort["periods"][str(period)]
                h.require(
                    len(grid) == period and sum(c["at_first"] for c in grid) == matched
                )
                h.require(
                    sum(c["observed_days"] for c in grid)
                    == len(cohort["single_observed_day"])
                )
                h.require(
                    all(0 <= c["at_first"] <= c["detected"] <= matched for c in grid)
                )
    for label, v in output.items():
        if label != "sellers":
            check_summary(v)
    all_rows = output["all"]
    h.require(
        all_rows["events"]
        == sum(v["all"]["events"] for v in output["sellers"].values())
    )
    h.require(all_rows["flags"]["known"] == output["previously_seen"]["events"])
    h.require(all_rows["flags"]["lower"] == output["lower"]["events"])
    h.require(all_rows["same_day_start"] == output["same_day"]["events"])
    h.require(
        output["seven_day_followup"]["events"] + all_rows["after"]["7"]["no_followup"]
        == all_rows["events"]
    )
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--measure", type=Path)
    mode.add_argument("--replay", type=Path)
    args = parser.parse_args()
    if args.measure:
        OUT.write_text(
            json.dumps(verify(run(args.measure)), sort_keys=True, indent=2) + "\n"
        )
    result = verify(json.loads(OUT.read_bytes()))
    if args.replay:
        h.require(run(args.replay) == result)
    print(result["all"]["events"], result["all"]["after"]["1"])
