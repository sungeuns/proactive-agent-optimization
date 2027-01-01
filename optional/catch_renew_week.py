"""Ten-panel episode coverage under a frozen, merchant-specific weekday policy."""

import argparse
import json
from collections import Counter
from datetime import date
from itertools import combinations
from typing import NamedTuple

from . import catch_renew_baskets as baskets

m = baskets.m
check, sha, encode = m.check, m.sha, m.encode
OUT = m.OUT.with_name("catch-renew-week.json")
PLAN = m.PLAN.with_name("catch-renew-week-plan.ko.md")
PIN = "c32f915e4c0345dcc5672b76721c759f44cc5420a1b2689cf9018f6991d4b1ff"
RESULT = "cad5737a7b738412931f7e07c521d9c361fc0e4bb6670c2c4308955e821741f3"
HORIZON = 10
BUDGETS = (1, 2, 3, 10)
SCHEDULES = ("uniform", "common", "weekday", "anchored", "direct")
ARMS = ("seller", "local", "seller_one", "local_one", "lowest")
STATUS = ("closed", "final", "open")
DIMENSIONS = (*STATUS, "timely", "clear", "short", "long")
COUNTS = (
    "lists",
    "tail",
    "eligible_lists",
    "final_lists",
    "complete_lists",
    "items_with_gap",
    "events",
    *STATUS,
    "clear",
    "short",
    "long",
)
FIELDS = (
    "hit",
    "miss",
    "picks",
    "outside",
    "duplicate",
    "list_hit",
    "gain",
    "loss",
    "closed_gain",
    "closed_loss",
    *DIMENSIONS,
)


class Item(NamedTuple):
    prices: tuple
    proof: tuple
    valid: dict
    status: dict
    uninterrupted: tuple


def item(values):
    """An observed normal is an episode key. A missing plate is never a normal."""
    check(len(values) == 11 and values[0] > 0)
    proof = [0] * 11
    uninterrupted = [False] * 11
    last = 0
    valid = {}
    status = {}
    clean = False
    for t, v in enumerate(values[1:], 1):
        if v < 0:
            if last in valid:
                status[last] = "closed"
            last = t
            clean = True
        elif not v:
            clean = False
        elif last and v < -values[last]:
            proof[t] = last
            uninterrupted[t] = clean
            valid.setdefault(last, []).append(t)
            status[last] = "final" if t == 10 else "open"
    return Item(tuple(values), tuple(proof), valid, status, tuple(uninterrupted))


def prepare(panels, days, dated=False):
    counts = Counter(dict.fromkeys(COUNTS, 0))
    groups = []
    for start, panel in enumerate(panels[:-10]):
        selected, tail = baskets.groups(start, panel)
        counts["tail"] += tail
        for keys in selected:
            items = tuple(
                item([row.get(key, (0, None))[0] for row in panels[start : start + 11]])
                for key in keys
            )
            groups.append((start if dated else days[start].weekday(), items))
            counts["lists"] += 1
            counts["eligible_lists"] += int(any(r.valid for r in items))
            counts["final_lists"] += int(any(r.proof[10] for r in items))
            gaps = sum(0 in r.prices for r in items)
            counts["items_with_gap"] += gaps
            counts["complete_lists"] += int(not gaps)
            for r in items:
                for event, indices in r.valid.items():
                    counts["events"] += 1
                    counts[r.status[event]] += 1
                    counts["short" if len(indices) == 1 else "long"] += 1
                    counts["clear"] += int(r.uninterrupted[indices[0]])
    return groups, dict(counts)


def run(items, slots, arm):
    """Only observed prices at booked times can affect decisions."""
    local = arm.startswith("local")
    single = arm.endswith("_one") or arm == "lowest"
    normal = [0] * len(items)
    used = set()
    picks = []
    for t in slots:
        choices = []
        for i, r in enumerate(items):
            price = r.prices[t]
            if price <= 0:
                if price < 0:
                    normal[i] = t
                continue
            if arm == "lowest":
                choices.append((price, i, 0))
            else:
                witness = normal[i] if local else r.proof[t]
                if witness and (i, witness) not in used and price < -r.prices[witness]:
                    choices.append((price, i, witness))
        if single and choices:
            choices = [min(choices)]
        for _, i, witness in choices:
            used.add((i, witness))
            picks.append((i, t))
    return picks


def grade(items, picks):
    hits = {}
    counts = Counter(picks=len(picks))
    for i, t in picks:
        r = items[i]
        event = r.proof[t]
        key = (i, event)
        if not event:
            counts["outside"] += 1
        elif key in hits:
            counts["duplicate"] += 1
        else:
            hits[key] = t
            indices = r.valid[event]
            counts[r.status[event]] += 1
            counts["timely"] += int(t <= indices[0] + 1)
            counts["clear"] += int(r.uninterrupted[t])
            counts["short" if len(indices) == 1 else "long"] += 1
    counts["hit"] = len(hits)
    counts["list_hit"] = int(bool(hits))
    return counts, hits


def utility(r, slots, local):
    # Item-level objective. No global borrowing or envelope cap while fitting.
    normal = last_pick = 0
    hits = set()
    timely = errors = 0
    for t in slots:
        price = r.prices[t]
        if price <= 0:
            if price < 0:
                normal = t
            continue
        key = normal if local else r.proof[t]
        if key and key != last_pick and price < -r.prices[key]:
            last_pick = key
            event = r.proof[t]
            if event and event not in hits:
                hits.add(event)
                timely += int(t <= r.valid[event][0] + 1)
            else:
                errors += 1
    return len(hits), timely, -errors


def fit(groups):
    # Preserve all observed price comparisons, including missing plates.
    frequency = [Counter() for _ in range(7)]
    for wd, items in groups:
        for r in items:
            prices = r.prices
            ranks = {v: i + 1 for i, v in enumerate(sorted(set(map(abs, prices))))}
            key = tuple((ranks[v] if v > 0 else -ranks[-v] if v else 0) for v in prices)
            frequency[wd][key] += 1
    support = [[(item(k), qty) for k, qty in row.items()] for row in frequency]
    plans = {}
    for k in BUDGETS:
        combos = list(combinations(range(1, 11), k))
        overall = [[(j * 10) // k for j in range(1, k + 1)] for _ in range(7)]
        result = {"uniform": overall}
        for local in (False, True):
            totals = Counter()
            stats = []
            for data in support:
                scores = {}
                for slots in combos:
                    hit = timely = error = 0
                    for trace, qty in data:
                        h, t, e = utility(trace, slots, local)
                        hit += h * qty
                        timely += t * qty
                        error += e * qty
                    scores[slots] = (hit, timely, error)
                    for i, part in enumerate(scores[slots]):
                        totals[slots, i] += part
                stats.append(scores)

            def best(
                wd=None, end=False, scores=stats, choices=combos, all_scores=totals
            ):
                rank = lambda key: (
                    scores[wd][key]
                    if wd is not None and support[wd]
                    else tuple(all_scores[key, i] for i in range(3))
                )
                return list(
                    max((key for key in choices if not end or key[-1] == 10), key=rank)
                )

            if local:
                result["direct"] = [best(d) for d in range(7)]
            else:
                result["common"] = [best() for _ in range(7)]
                result["weekday"] = [best(d) for d in range(7)]
                result["anchored"] = [best(d, True) for d in range(7)]
        plans[str(k)] = result
    return plans


def paired(items, counts, hits, baseline):
    gain = hits.keys() - baseline.keys()
    loss = baseline.keys() - hits.keys()
    counts["gain"] = len(gain)
    counts["loss"] = len(loss)
    counts["closed_gain"] = sum(items[i].status[s] == "closed" for i, s in gain)
    counts["closed_loss"] = sum(items[i].status[s] == "closed" for i, s in loss)
    return counts


def score(groups, counts, plans):
    budgets = {}
    for k in BUDGETS:
        names = SCHEDULES if k != 10 else ("uniform",)
        results = {
            name: {arm: Counter(dict.fromkeys(FIELDS, 0)) for arm in ARMS}
            for name in names
        }
        for wd, items in groups:
            memo = {}
            for name in names:
                slots = tuple(plans[str(k)][name][wd])
                for arm in ARMS:
                    token = (slots, arm)
                    if token not in memo:
                        stats, hits = grade(items, run(items, slots, arm))
                        baseline = (
                            hits
                            if name == "uniform"
                            else memo[tuple(plans[str(k)]["uniform"][wd]), arm][1]
                        )
                        memo[token] = (paired(items, stats, hits, baseline), hits)
                    results[name][arm].update(memo[token][0])
        for result in results.values():
            for row in result.values():
                row["miss"] = counts["events"] - row["hit"]
        budgets[str(k)] = {
            "visits": len(groups) * k,
            "checks": len(groups) * k * 16,
            "schedules": results,
        }
    return {"counts": counts, "budgets": budgets}


def sources():
    return {
        "plan": sha(PLAN.read_bytes()),
        "baskets": baskets.RESULT,
        "minimum": m.RESULT,
        "training": m.n.DATA["supplement"][2],
        "archive": m.e.INPUT_SHA,
    }


def rolling(training, train_days, days):
    calendars = {str(k): {name: [] for name in SCHEDULES} for k in BUDGETS}
    history = []
    for day in days[:-10]:
        prior = [
            (train_days[i].weekday(), items)
            for i, items in training
            if train_days[i + 10] < day
        ]
        learned = fit(prior) if prior else None
        history.append(
            {
                "day": day.isoformat(),
                "lists": len(prior),
                "last": max(
                    (
                        train_days[i + 10].isoformat()
                        for i, _ in training
                        if train_days[i + 10] < day
                    ),
                    default=None,
                ),
            }
        )
        for k in BUDGETS:
            for name in SCHEDULES:
                slots = (
                    learned[str(k)][name][day.weekday()]
                    if learned
                    else [j * 10 // k for j in range(1, k + 1)]
                )
                calendars[str(k)][name].append(slots)
    return calendars, history


def replay():
    check(sources()["plan"] == PIN)
    inputs = m.inputs()
    results = {}
    plans = None
    for name in m.SAMPLES:
        base, files, store = inputs[name]
        days = [date.fromisoformat(r["day"]) for r in files]
        panels = [m.panel(base, f, store, name.startswith("coles"))[0] for f in files]
        groups, counts = prepare(panels, days, True)
        indexed = groups
        groups = [(days[i].weekday(), items) for i, items in indexed]
        if name == "coles34":
            training, train_days = indexed, days
            plans = fit(groups)
        check(plans is not None)
        results[name] = score(groups, counts, plans)
        if name == "wool22":
            calendars, history = rolling(training, train_days, days)
            results["wool_prior"] = score(indexed, counts, calendars)
    return validate(
        {
            "sources": sources(),
            "plans": plans,
            "rolling": calendars,
            "history": history,
            "samples": results,
        }
    )


def validate(doc):
    check(doc["sources"] == sources() and sources()["plan"] == PIN)
    check(
        sha(PLAN.read_bytes().split(b"\n## ")[0])
        == "1577899db242db9f3acd27f7e4274224b690221b085897a4963527e224d8a7d2"
    )
    previous = baskets.read()["stores"]
    data = doc["samples"]
    check(set(data) == set(m.SAMPLES) | {"wool_prior"})
    dates = m.inputs()
    wool = dates["wool22"][1]
    train = dates["coles34"][1]
    check(train[-1]["day"] < dates["coles22"][1][0]["day"])
    check(len(doc["history"]) == 12)
    for i, row in enumerate(doc["history"]):
        check(row["day"] == wool[i]["day"])
        check((row["last"] is None) == (row["lists"] == 0))
        if row["last"] is not None:
            check(
                row["last"] < row["day"]
                and row["last"] in {r["day"] for r in train[10:]}
            )
        if i:
            check(row["lists"] >= doc["history"][i - 1]["lists"])
    for field, length in (("plans", 7), ("rolling", 12)):
        plans = doc[field]
        check(set(plans) == set(map(str, BUDGETS)))
        for key, policies in plans.items():
            check(set(policies) == set(SCHEDULES))
            for rule, dates_ in policies.items():
                check(len(dates_) == length)
                for i, slots in enumerate(dates_):
                    check(len(slots) == int(key) and slots == sorted(set(slots)))
                    check(all(type(t) is int and 1 <= t <= 10 for t in slots))
                    if rule == "uniform" or (
                        field == "rolling" and not doc["history"][i]["lists"]
                    ):
                        check(
                            slots
                            == [10 * j // int(key) for j in range(1, int(key) + 1)]
                        )
                    if rule == "anchored":
                        check(slots[-1] == 10)
    for name, sample in data.items():
        counts = sample["counts"]
        check(
            set(counts) == set(COUNTS)
            and all(type(n) is int and n >= 0 for n in counts.values())
        )
        check(
            counts["events"]
            == sum(counts[k] for k in STATUS)
            == counts["short"] + counts["long"]
        )
        check(counts["final_lists"] <= counts["eligible_lists"] <= counts["lists"])
        check(
            counts["clear"] <= counts["events"]
            and counts["items_with_gap"] <= counts["lists"] * 16
        )
        check(set(sample["budgets"]) == set(map(str, BUDGETS)))
        if name == "wool6":
            check(not any(counts.values()))
        if name in previous:
            old = previous[name]["10"]["total"]
            check(
                counts["lists"] == old["groups"]
                and counts["final_lists"] == old["eligible"]
            )
            check(
                counts["complete_lists"] == old["complete"]
                and counts["tail"] == old["tail"]
            )
            final = sample["budgets"]["1"]["schedules"]["uniform"]
            check(
                final["seller_one"]["hit"] == old["proof_hit"]
                and final["lowest"]["hit"] == old["plain_hit"]
            )
            check(
                sample["budgets"]["2"]["schedules"]["uniform"]["local_one"]["hit"]
                == old["extra_hit"]
            )
        for k, budget in sample["budgets"].items():
            check(budget["visits"] == counts["lists"] * int(k))
            check(budget["checks"] == 16 * budget["visits"])
            choices = budget["schedules"]
            check(set(choices) == ({"uniform"} if k == "10" else set(SCHEDULES)))
            if name == "wool_prior":
                check(counts == data["wool22"]["counts"])
                check(
                    choices["uniform"]
                    == data["wool22"]["budgets"][k]["schedules"]["uniform"]
                )
            for schedule, arms in choices.items():
                check(set(arms) == set(ARMS))
                for arm, row in arms.items():
                    reference = choices["uniform"][arm]
                    check(
                        set(row) == set(FIELDS)
                        and all(type(v) is int and v >= 0 for v in row.values())
                    )
                    check(row["hit"] + row["miss"] == counts["events"])
                    check(
                        row["hit"]
                        == sum(row[x] for x in STATUS)
                        == row["short"] + row["long"]
                    )
                    check(
                        row["timely"] <= row["hit"]
                        and row["list_hit"] <= min(counts["eligible_lists"], row["hit"])
                    )
                    check(
                        all(
                            row[x] <= counts[x]
                            for x in (*STATUS, "short", "long", "clear")
                        )
                    )
                    check(
                        row["picks"] == row["hit"] + row["outside"] + row["duplicate"]
                    )
                    check(
                        row["picks"]
                        <= budget["checks" if arm in ("seller", "local") else "visits"]
                    )
                    for score_name, prefix, denom in (
                        ("hit", "", "events"),
                        ("closed", "closed_", "closed"),
                    ):
                        gain, loss = row[prefix + "gain"], row[prefix + "loss"]
                        check(row[score_name] - reference[score_name] == gain - loss)
                        check(gain <= row[score_name] and loss <= reference[score_name])
                        check(gain + reference[score_name] <= counts[denom])
                        if schedule == "uniform":
                            check(gain == loss == 0)
                    if arm.startswith("seller"):
                        check(row["outside"] == row["duplicate"] == 0)
                    if arm == "seller" and schedule in ("uniform", "anchored"):
                        check(row["final"] == counts["final"])
                check(arms["seller"]["hit"] >= arms["seller_one"]["hit"])
                if k == "10":
                    check(
                        arms["seller"] == arms["local"]
                        and arms["seller"]["hit"]
                        == arms["seller"]["timely"]
                        == counts["events"]
                    )
                    check(arms["seller_one"] == arms["local_one"])
    return doc


def verify():
    data = OUT.read_bytes()
    check(sha(data) == RESULT)
    doc = json.loads(data)
    check(encode(doc) == data)
    return validate(doc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    doc = verify()
    if parser.parse_args().replay:
        check(encode(replay()) == encode(doc))
    for name, sample in doc["samples"].items():
        print(
            name,
            sample["counts"]["events"],
            {
                k: q["schedules"].get("weekday", q["schedules"]["uniform"])["seller"][
                    "hit"
                ]
                for k, q in sample["budgets"].items()
            },
        )
