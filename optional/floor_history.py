"""Chronological replay of finite quote slots. No live personal lookups."""

import argparse
import json
import random
from dataclasses import dataclass, replace
from pathlib import Path

from . import quote_filter as q

OUT = q.OUT.with_name("floor-history.json")
DAYS = q.TEST_DAYS
SEED = 47061
CAPS = (100, 500, 2500, 10000, None)
METHODS = ("max", "item", "scope")
IMPAIRED = ("missing", "previous", "warm", "offline")


@dataclass
class Panel:
    watches: list
    truth: list
    demand: list
    day: list
    previous: bool


def possible_fees(room):
    return (room >= 0) + (room >= 199) + (room >= 499)


def prepare(watches, percent=10, impairment="online"):
    """The grader is unchanged when the agent loses public updates."""
    if not 1 <= percent <= 100 or impairment not in ("online", *IMPAIRED):
        raise ValueError("Invalid setting")
    demand = [0] * DAYS
    truth = []
    fees = []
    limits = []
    listed = []
    for w in watches:
        applies = w.rank < percent
        qualified, _ = q.trace(replace(w, item_coupon=applies), 5, "listed")
        truth.append(qualified)
        if qualified:
            demand[q.first(qualified).bit_length() - 1] += 1
        limits.append(w.anchor * 95 // 100)
        fees.append(w.fee)
        listed.append(applies)
    timeline = []
    missing = random.Random(SEED + 1)
    previous = impairment in ("previous", "warm")
    for d in range(DAYS):
        orders = {}
        active = {k: [] for k in METHODS}
        slack = {}
        prior = {}
        item = {}
        offline = impairment == "offline" and d in (6, 7)
        for i, w in enumerate(watches):
            if offline or not w.prices[d]:
                continue
            if impairment == "missing" and missing.randrange(10) == 0:
                continue
            if impairment == "previous" and not d:
                continue
            price = w.prices[max(0, d - int(previous))]
            if not price:
                continue
            reduced = q.net(price, 10)
            if reduced > limits[i]:
                continue
            active["max"].append(i)
            slack[i] = limits[i] - price
            # Member chance 1/5, three equally likely fees. No individual
            # membership, future price or private quote enters this ranking.
            base = possible_fees(slack[i])
            extra = possible_fees(limits[i] - reduced) - base
            prior[i] = base * 500 + extra * percent
            minimum = reduced if listed[i] else price
            if minimum <= limits[i]:
                active["item"].append(i)
                item[i] = base * 5 + extra * listed[i]
                if minimum + fees[i] <= limits[i]:
                    active["scope"].append(i)
        for method, ids in active.items():
            orders[method, "fixed"] = ids
            orders[method, "slack"] = sorted(ids, key=slack.get, reverse=True)
        orders["scope", "delivered"] = sorted(
            active["scope"], key=lambda i: slack[i] - fees[i], reverse=True
        )
        orders["max", "expected"] = sorted(active["max"], key=prior.get, reverse=True)
        orders["item", "expected"] = sorted(active["item"], key=item.get, reverse=True)
        orders["scope", "keep_order"] = sorted(
            active["scope"], key=item.get, reverse=True
        )
        orders["scope", "expected"] = sorted(
            active["scope"], key=lambda i: slack[i] >= fees[i], reverse=True
        )
        timeline.append(orders)
    return Panel(watches, truth, demand, timeline, previous)


def allowance(limit, day, used, carry):
    if not carry:
        return limit
    if limit != 500:
        raise ValueError("Only the daily 500 plan has a carry variant")
    return min(2500, (day + 1) * limit - used)


def queue(panel, method, order, ruling, limit, carry=False):
    if ruling not in ("same", "low") or (limit is not None and limit < 0):
        raise ValueError("Invalid policy")
    same = ruling == "same"
    calls = 0
    soon = reached = 0
    on_time = set()
    done = [False] * len(panel.watches)
    for d, opportunities in enumerate(panel.day):
        if d % q.WEEK == 0:
            checked = set()
            lowest = {}
        spent = 0
        budget = allowance(limit, d, calls, carry)
        for i in opportunities[method, order]:
            if budget is not None and spent >= budget:
                break
            if done[i]:
                continue
            observed = panel.watches[i].prices[max(0, d - int(panel.previous))]
            if same and (i, observed) in checked:
                continue
            if not same and i in lowest and lowest[i] <= observed:
                continue
            spent += 1
            # Only the quote response can populate a rejection cache.
            truth = panel.truth[i]
            bit = 1 << d
            if truth & bit:
                done[i] = True
                reached += 1
                initial = q.first(truth)
                if initial == bit:
                    on_time.add(i)
                if initial == bit or initial * 2 == bit:
                    soon += 1
            else:
                actual = panel.watches[i].prices[d]
                if same:
                    checked.add((i, actual))
                else:
                    lowest[i] = min(lowest.get(i, actual), actual)
        calls += spent
    return {
        "calls": calls,
        "first": len(on_time),
        "by_next": soon,
        "any": reached,
        "not_eligible": calls - reached,
    }, on_time


def compare(panel, cap, order, ruling, carry=False):
    rows = {}
    immediate = {}
    for name in METHODS:
        rows[name], immediate[name] = queue(panel, name, order, ruling, cap, carry)
    if order == "slack":
        rows["delivered"], _ = queue(panel, "scope", "delivered", ruling, cap, carry)
    for name in ("max", "item"):
        rows[name]["gained_by_scope"] = len(immediate["scope"] - immediate[name])
        rows[name]["lost_by_scope"] = len(immediate[name] - immediate["scope"])
    if order == "expected":
        same, successful = queue(panel, "scope", "keep_order", ruling, cap, carry)
        same["gained_vs_item"] = len(successful - immediate["item"])
        same["lost_vs_item"] = len(immediate["item"] - successful)
        rows["keep_order"] = same
    ceiling = 0
    for d, n in enumerate(panel.demand):
        capacity = allowance(cap, d, ceiling, carry)
        ceiling += n if capacity is None else min(capacity, n)
    return {"ceiling": ceiling, "routes": rows}


def key(cap, order, ruling, impairment="online"):
    return f"{'all' if cap is None else cap}-{order}-{ruling}-{impairment}"


def study(watches, percent, check):
    panel = prepare(watches, percent)
    rows = {}
    for cap in CAPS:
        for order in ("slack", "fixed", "expected"):
            for ruling in ("low", "same"):
                if percent != 10 and (ruling == "same" or order == "fixed"):
                    continue
                if cap is None and order != "slack":
                    continue
                rows[key(cap, order, ruling)] = compare(panel, cap, order, ruling)
    counts = sum(panel.demand)
    if percent == 10:
        q.pool.require(counts == check["eligible"])
        for order in ("slack", "expected"):
            rows[key(500, order, "low", "carry")] = compare(
                panel, 500, order, "low", True
            )
        for ruling in ("same", "low"):
            route = rows[key(None, "slack", ruling)]["routes"]
            for name in METHODS:
                q.pool.require(
                    route[name]["calls"]
                    == check["methods"][f"{name}_{ruling}"]["calls"]
                )
                q.pool.require(route[name]["first"] == counts)
        for bad in IMPAIRED:
            partial = prepare(watches, percent, bad)
            q.pool.require(partial.truth == panel.truth)
            rows[key(500, "slack", "low", bad)] = compare(partial, 500, "slack", "low")
            rows[key(500, "expected", "low", bad)] = compare(
                partial, 500, "expected", "low"
            )
            del partial
    return {"first_by_day": panel.demand, "eligible": counts, "runs": rows}


def aggregate(report, name, percent=10):
    panels = [section[str(percent)] for section in report.values()]
    rows = [p["runs"][name] for p in panels]
    return {
        "eligible": sum(p["eligible"] for p in panels),
        "ceiling": sum(row["ceiling"] for row in rows),
        "routes": {
            route: {
                metric: sum(row["routes"][route][metric] for row in rows)
                for metric in data
            }
            for route, data in rows[0]["routes"].items()
        },
    }


def run(folder):
    previous = json.loads(q.OUT.read_bytes())
    report = {}
    for month in q.MONTHS:
        watches, source = q.cohort(folder, month)
        q.pool.require(previous[month]["source"] == source)
        random.Random(SEED).shuffle(watches)
        report[month] = {"source": source}
        for percent in (1, 10, 100):
            stats = study(watches, percent, previous[month]["cases"]["listed"])
            q.pool.require(
                stats["eligible"]
                == previous[month]["sweep"]["percent_1_to_100"][percent - 1][0]
            )
            report[month][str(percent)] = stats
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?")
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    if args.folder:
        report = run(args.folder)
        raw = json.dumps(report, sort_keys=True, indent=2) + "\n"
        if args.save:
            with OUT.open("x") as file:
                file.write(raw)
        else:
            q.pool.require(OUT.read_text() == raw)
    elif args.save:
        parser.error("--save requires the input folder")
    else:
        report = json.loads(OUT.read_bytes())
    print(json.dumps(aggregate(report, key(500, "expected", "low")), indent=2))
