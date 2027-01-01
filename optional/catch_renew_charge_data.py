"""Freight visibility and limited checks on counterfactual Olist watch queues."""

import argparse
import json
from bisect import bisect_right, insort
from collections import Counter, defaultdict
from datetime import date
from fractions import Fraction
from hashlib import sha256
from pathlib import Path
from typing import NamedTuple
from zipfile import ZipFile

from . import zone_history as olist

OUT = olist.ROOT / "results/measured/catch-renew-charge-data.json"
PIN = "342105195ba1bec2ff51417034798f4e038dafd25976eb8f6924295ba90a9f42"
BUDGETS = (1, 2, 4, 8, 128)
FREIGHT_STEPS = {"floor10": 1000, "floor5": 500, "floor1": 100, "current": 1}
PRUNE = {"cdf25": Fraction(1, 4), "cdf50": Fraction(1, 2)}
METHODS = (
    "unit",
    "margin",
    "remember",
    "median",
    "cdf",
    *PRUNE,
    "strict",
    *FREIGHT_STEPS,
)
SPLIT = date(2018, 1, 1).toordinal()
CREDIT = olist.CREDIT | {
    "changes": "Selected repeat observations of delivered single-line orders. Counterfactual freight ranking and cart budgets. Only research aggregates retained."
}


def check(value):
    if not value:
        raise ValueError("Invalid historical freight replay")


def sources():
    content = Path(__file__).read_bytes()
    marker = f'\nPIN = "{PIN}"'.encode()
    check(content.count(marker) == 1)
    return {
        "credit": CREDIT,
        "archive": olist.ZIP_SHA,
        "loader": olist.digest(Path(olist.__file__)),
        "script": sha256(content.replace(marker, b'\nPIN = ""')).hexdigest(),
        "budgets": list(BUDGETS),
        "methods": list(METHODS),
        "freightStepCents": FREIGHT_STEPS,
        "regionWeight": 5,
    }


class Watch(NamedTuple):
    # Never serialize order-, product-, region-, or buyer-level identifiers.
    region: tuple
    initial: olist.Order
    current: olist.Order
    limit: int


class Ranked(NamedTuple):
    watch: Watch
    median: int
    cdf: Fraction


def region(o, level):
    n = ("state", "prefix", "buyer").index(level)
    return (o.state, o.prefix, o.buyer)[: n + 1]


def pairs(orders, level, percent):
    """Use the first day if unambiguous, then the first purchase after delivery."""
    series = defaultdict(lambda: defaultdict(list))
    for r in orders:
        series[r.seller, r.product, region(r, level)][r.day].append(r)
    counts = Counter(
        dict.fromkeys(
            ("anchorConflict", "noNext", "nextConflict", "over", "possible"), 0
        )
    )
    observations = []
    for (_, _, area), times in series.items():
        anchor = times[min(times)]
        if len({(r.price, r.cost) for r in anchor}) != 1:
            counts["anchorConflict"] += 1
            continue
        last = max(r.delivered for r in anchor)
        day = min((d for d in times if d > last), default=None)
        if day is None:
            counts["noNext"] += 1
            continue
        later = times[day]
        if len({(r.price, r.cost) for r in later}) != 1:
            counts["nextConflict"] += 1
            continue
        initial = anchor[0]
        limit = (initial.price + initial.cost) * percent // 100
        if later[0].price > limit:
            counts["over"] += 1
            continue
        observations.append(Watch(area, initial, later[0], limit))
        counts["possible"] += 1
    return dict(counts), observations


def rankable(orders, watches):
    # At the time each offer is observed, use only past completed orders for
    # a seller's own state-level freight distribution and a broader prior.
    history = sorted(orders, key=lambda r: r.delivered)
    by_state = defaultdict(list)
    local = defaultdict(list)
    i = 0
    for watch in sorted(watches, key=lambda w: w.current.day):
        q = watch.current
        while i < len(history) and history[i].delivered < q.day:
            old = history[i]
            insort(by_state[old.state], old.cost)
            insort(local[old.seller, old.state], old.cost)
            i += 1
        all_rates = by_state[q.state]
        rates = local[q.seller, q.state]
        check(all_rates and rates)
        room = watch.limit - q.price
        prior = Fraction(bisect_right(all_rates, room), len(all_rates))
        # Shrink the local success fraction toward 5 hypothetical state draws.
        prob = (bisect_right(rates, room) + 5 * prior) / (len(rates) + 5)
        yield Ranked(watch, rates[(len(rates) - 1) // 2], prob)


def order(group, method):
    def published(x):
        # Experimental public tariff band for this route and quantity. No cap
        # is transmitted. At checkout the actual charge must still be checked.
        step = FREIGHT_STEPS[method]
        return x.watch.current.cost // step * step

    def priority(x):
        _, a, b, cap = x.watch
        room = cap - b.price
        unit = Fraction(a.price - b.price, a.price)
        remembered = Fraction(room - a.cost, cap)
        score = (
            Fraction(room - published(x), cap)
            if method in FREIGHT_STEPS
            else {
                "unit": unit,
                "margin": Fraction(room, cap),
                "remember": remembered,
                "strict": remembered,
                "median": Fraction(room - x.median, cap),
                "cdf": x.cdf,
            }[method]
        )
        return (-score, b.day, b.seller, b.product)

    if method in PRUNE:
        group = [x for x in group if x.cdf >= PRUNE[method]]
        method = "cdf"
    elif method == "strict":
        group = [
            x
            for x in group
            if x.watch.current.price + x.watch.initial.cost <= x.watch.limit
        ]
    elif method in FREIGHT_STEPS:
        group = [
            x for x in group if x.watch.current.price + published(x) <= x.watch.limit
        ]
    return sorted(group, key=priority)


def eligible(x):
    _, _, b, limit = x.watch
    return b.price + b.cost <= limit


def sheet(groups):
    def cells():
        return {"hits": 0, "checks": 0, "queuesWithHit": 0, "noUnitDrop": 0}

    result = {
        "queues": len(groups),
        "offers": 0,
        "eligible": 0,
        "noUnitDrop": 0,
        "queuesWithOpportunity": 0,
        "single": 0,
        "mixed": 0,
        "maxSize": 0,
        "byBudget": {
            str(n): {"ceiling": 0, "arms": {m: cells() for m in METHODS}}
            for n in BUDGETS
        },
    }
    for group in groups:
        e = sum(map(eligible, group))
        result["maxSize"] = max(result["maxSize"], len(group))
        result["offers"] += len(group)
        result["eligible"] += e
        result["noUnitDrop"] += sum(
            eligible(x) and x.watch.current.price >= x.watch.initial.price
            for x in group
        )
        result["queuesWithOpportunity"] += int(e > 0)
        result["single"] += int(len(group) == 1)
        result["mixed"] += int(0 < e < len(group))
        for n in BUDGETS:
            result["byBudget"][str(n)]["ceiling"] += min(n, e)
        for method in METHODS:
            ranked = order(group, method)
            for n in BUDGETS:
                decisions = ranked[:n]
                hit = [x for x in decisions if eligible(x)]
                cell = result["byBudget"][str(n)]["arms"][method]
                cell["hits"] += len(hit)
                cell["queuesWithHit"] += int(bool(hit))
                cell["checks"] += len(decisions)
                cell["noUnitDrop"] += sum(
                    x.watch.current.price >= x.watch.initial.price for x in hit
                )
    return result


def queues(ranked, days):
    groups = defaultdict(list)
    for r in ranked:
        groups[(r.watch.current.day - 1) // days, r.watch.region].append(r)
    return groups


def data(orders):
    panels = {}
    for level, percent in (
        ("state", 95),
        ("state", 90),
        ("state", 99),
        ("prefix", 95),
        ("buyer", 95),
    ):
        counts, watches = pairs(orders, level, percent)
        ranked = list(rankable(orders, watches))
        daily = queues(ranked, 1)
        tabs = {"day": sheet(daily.values())}
        if level == "state" and percent == 95:
            tabs["week"] = sheet(queues(ranked, 7).values())
            for late in (False, True):
                tabs["2018" if late else "earlier"] = sheet(
                    [g for (d, _), g in daily.items() if (d + 1 >= SPLIT) == late]
                )
            tabs["competing"] = sheet([g for g in daily.values() if len(g) > 1])
            tabs["small"] = sheet([g for g in daily.values() if len(g) <= 20])
        panels[level + str(percent)] = {"counts": counts, "tables": tabs}
    return panels


def replay(path=olist.SOURCE):
    check(olist.digest(path) == olist.ZIP_SHA)
    with ZipFile(path) as arc:
        check(len(set(arc.namelist())) == len(arc.namelist()))
        orders, counts = olist.purchase_rows(
            *(olist.read(arc, k) for k in olist.HEADERS)
        )
    doc = {"source": sources(), "filter": counts, "panels": data(orders)}
    audit(doc)
    return doc


def audit_sheet(row):
    check(0 <= row["noUnitDrop"] <= row["eligible"] <= row["offers"])
    check(0 <= row["single"] <= row["queues"] <= row["offers"])
    check(
        0
        <= row["mixed"]
        <= row["queuesWithOpportunity"]
        <= min(row["eligible"], row["queues"])
    )
    check(row["single"] + row["mixed"] <= row["queues"])
    prev = None
    for n in BUDGETS:
        stats = row["byBudget"][str(n)]
        arms = stats["arms"]
        check(set(arms) == set(METHODS))
        check(arms["current"]["checks"] == arms["current"]["hits"] == stats["ceiling"])
        check(arms["current"]["queuesWithHit"] == row["queuesWithOpportunity"])
        check(arms["strict"]["hits"] <= arms["remember"]["hits"])
        for k in ("hits", "checks"):
            check(arms["cdf50"][k] <= arms["cdf25"][k] <= arms["cdf"][k])
        for m, v in arms.items():
            check(0 <= v["noUnitDrop"] <= min(v["hits"], row["noUnitDrop"]))
            check(
                0 <= v["queuesWithHit"] <= min(v["hits"], row["queuesWithOpportunity"])
            )
            check(v["hits"] <= v["checks"] <= min(row["offers"], n * row["queues"]))
            check(v["hits"] <= stats["ceiling"] <= row["eligible"])
            if m != "strict" and m not in PRUNE and m not in FREIGHT_STEPS:
                check(v["checks"] == arms["unit"]["checks"])
            if n == 1:
                check(v["hits"] == v["queuesWithHit"])
            if prev:
                check(all(v[k] >= prev[m][k] for k in v))
        if n >= row["maxSize"]:
            check(
                all(
                    arms[m]["hits"] == row["eligible"]
                    for m in METHODS
                    if m != "strict" and m not in PRUNE
                )
            )
        charges = [arms[m]["checks"] for m in ("unit", *FREIGHT_STEPS)]
        check(charges == sorted(charges, reverse=True))
        prev = arms


def audit(doc):
    check(doc["source"] == sources())
    check(doc["filter"]["outcomes"]["used"] == 86835)
    p = doc["panels"]
    check(set(p) == {"state95", "state90", "state99", "buyer95", "prefix95"})
    for key, entry in p.items():
        tabs = entry["tables"]
        check(tabs["day"]["offers"] == entry["counts"]["possible"])
        for row in tabs.values():
            audit_sheet(row)
        if key != "state95":
            check(set(tabs) == {"day"})
    t = p["state95"]["tables"]
    check(set(t) == {"day", "week", "2018", "earlier", "competing", "small"})
    for k in ("eligible", "offers", "noUnitDrop"):
        check(t["day"][k] == t["week"][k])
    for k in (
        "eligible",
        "offers",
        "noUnitDrop",
        "queues",
        "single",
        "mixed",
        "queuesWithOpportunity",
    ):
        check(t["earlier"][k] + t["2018"][k] == t["day"][k])
    for n, results in t["day"]["byBudget"].items():
        for m, c in results["arms"].items():
            for k, nr in c.items():
                check(
                    sum(t[j]["byBudget"][n]["arms"][m][k] for j in ("earlier", "2018"))
                    == nr
                )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--raw", action="store_true")
    args = parser.parse_args()
    raw = OUT.read_bytes()
    check(sha256(raw).hexdigest() == PIN)
    d = json.loads(raw)
    audit(d)
    if args.raw:
        check(replay() == d)
    print(
        "Olist freight queues", d["panels"]["state95"]["tables"]["day"]["eligible"], PIN
    )


if __name__ == "__main__":
    main()
