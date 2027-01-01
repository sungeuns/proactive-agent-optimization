"""Compare symmetric cart calls against batched change feeds and private fee learning."""

import argparse
import json
from collections import Counter
from pathlib import Path

from tools.sale_times import require, unique

from . import sieve_demand as sieve
from .fold import digest

stow = sieve.stow
PLAN = sieve.PLAN.with_name("booth-demand-plan.ko.md")
OUT = sieve.OUT.with_name("booth-demand.json")
PIN = "d38eb9c09f8f0c2cb97a0f5ca91f2cb496c01f443e3b705890cb02f783b35c9e"
EXACT = ("pair", "rank", "sieve", "hybrid")
FEEDS = ("delta", *EXACT)
TRIALS = ("normal", "retry")


def signals(path, public, quote):
    """Form price/version feeds with no private cap or personalization."""
    sends = {k: set() for k in ("price", "delta", "pair", "rank")}
    repeats = Counter()
    prior = {}
    last = None
    for t, unit in enumerate(path):
        if not unit:
            continue
        group = t // 28, unit < 2000
        key = unit, group
        if last is None or unit != last[0]:
            sends["price"].add(t)
        if key != last:
            sends["delta"].add(t)
        last = key
        repeats[key] += 1
        if repeats[key] <= 2:
            sends["pair"].add(t)
        minima = prior.get(group, [])
        if (
            sieve.lower(unit, t, "required") <= public
            and sum(u <= unit for u in minima) < 2
        ):
            sends["rank"].add(t)
        prior[group] = sorted([*minima, unit])[:2]
    sent, work = sieve.filter_prices(path, public, "required_reuse", quote)
    sends["sieve"] = {t for t, _ in sent}
    return sends, work["carts"]


def local(path, ticks, cap, quote):
    """A buyer learns a private SKU fee only after a quote. Always refresh a qualifying total."""
    learned = {}
    misses = 0
    costs = []
    for t in sorted(ticks):
        unit = path[t]
        if sieve.lower(unit, t, "required") > cap:
            continue
        key = t // 28, unit < 2000
        if key in learned and unit + learned[key] > cap:
            continue
        total = quote(t)
        require(total >= sieve.lower(unit, t, "required"))
        require(key not in learned or total == unit + learned[key])
        learned[key] = total - unit
        if total <= cap:
            costs.append((t, misses))
            if len(costs) == 2:
                break
        else:
            misses += 1
    return [t for t, _ in costs], tuple(
        costs[i][1] if i < len(costs) else misses for i in range(2)
    )


def tally(cohorts, daily, slots, free):
    frequencies = Counter(i for group in cohorts for i, _ in group)
    anchors = stow.anchor.anchors(daily, frequencies)
    row = Counter(
        products=len(frequencies),
        buyers=len(cohorts),
        multi=0,
        seller=0,
        central=0,
        valid=0,
        register=0,
        pairs=0,
        first=0,
        second=0,
        days=0,
    )
    plans = {}
    for item, n in frequencies.items():
        path = [tick.get(item) for tick in slots]
        truth = {
            r[0]: r[3]
            for r in stow.basis.announcements(slots, item, item in free, 0, 1)
        }
        high, _, days = anchors[item]
        public = high * 95 // 100
        sends, carts = signals(path, public, truth.__getitem__)
        row["valid"] += len(truth)
        row["days"] += days
        row["seller"] += carts
        row["central"] += carts if n > 1 else 0
        row["multi"] += int(n > 1)
        sends["hybrid"] = sends["sieve" if n > 1 else "rank"]
        for policy, ticks in sends.items():
            row["posts_" + policy] += len(ticks)
        plans[item] = (path, truth, sends, public)
    for group in cohorts:
        require(group and len(group) == len({i for i, _ in group}))
        row["register"] += stow.pack(len(group), 16)
        row["pairs"] += len(group)
        events = {
            k: Counter()
            for k in (
                *FEEDS,
                "price",
                *(trial + "_" + k for trial in TRIALS for k in ("poll", *FEEDS)),
            )
        }
        for item, cap in group:
            path, truth, sends, public = plans[item]
            require(cap <= public)
            goals = [t for t, v in truth.items() if v <= cap][:2]
            row["first"] += bool(goals)
            row["second"] += len(goals) == 2
            for method, ticks in sends.items():
                events[method].update(ticks)
                if method in ("price", "delta"):
                    for index, label in enumerate(("first", "second")):
                        row[method + "_miss_" + label] += int(
                            index < len(goals) and goals[index] not in ticks
                        )
                    row[method + "_lost_retry"] += int(
                        len(goals) == 2
                        and not any(t > goals[0] and truth[t] <= cap for t in ticks)
                    )
                else:
                    require(set(goals) <= ticks)
            observed, learn = local(path, truth, cap, truth.__getitem__)
            require(observed == goals)
            for policy in ("delta", "pair", "rank"):
                hits, fails = local(path, sends[policy], cap, truth.__getitem__)
                if policy == "delta":
                    require(hits[:1] == goals[:1] and fails[0] == learn[0])
                else:
                    require(hits == goals and fails == learn)
            for j, trial in enumerate(TRIALS):
                end = goals[j] + 1 if j < len(goals) else len(slots)
                row[trial + "_learn"] += learn[j]
                row[trial + "_private"] += learn[j] if frequencies[item] == 1 else 0
                events[trial + "_poll"].update(range(end))
                for method in FEEDS:
                    events[trial + "_" + method].update(
                        t for t in sends[method] if t < end
                    )
        for name, counts in events.items():
            row[name] += sum(stow.pack(n, 16) for n in counts.values())
    return dict(row)


def monthly(root, month):
    cohorts, daily, slots = stow.read(root, month)
    free = {
        sku
        for group in cohorts
        for sku, _ in group
        if stow.source.lead.pool.assignment("unsignalled-products", sku)[0] < 5
    }
    row = tally(cohorts, daily, slots, free)
    print(month, costs(row), flush=True)
    return row


def sources():
    return {
        p.name: digest(p)
        for p in (PLAN, sieve.OUT, stow.OUT, Path(sieve.__file__), Path(stow.__file__))
    }


def build(root):
    return {
        "sources": sources(),
        "months": {month: monthly(root, month) for month in stow.basis.MONTHS},
    }


def totals(data):
    result = Counter()
    for row in data["months"].values():
        result.update(row)
    return dict(result)


def costs(row, calls=1, trial="normal", stop=False, extra=0, known=False):
    """Requests. Extra is a surcharge for Sieve only. Learning costs are symmetric."""
    require(type(calls) is int and calls in (1, 3) and trial in TRIALS)
    require(
        type(stop) is bool and type(known) is bool and type(extra) is int and extra >= 0
    )
    prefix = trial + "_"
    common = row["register"] + calls * (
        row["first"] + (row["second"] if trial == "retry" else 0)
    )
    learn = 0 if known else row[prefix + "learn"]
    private = 0 if known else row[prefix + "private"]
    fees = {
        "delta": learn,
        "pair": learn,
        "rank": learn,
        "sieve": row["seller"],
        "hybrid": row["central"] + private,
    }
    result = {"poll": common + row[prefix + "poll"] + calls * learn}
    for key, count in fees.items():
        if key == "delta" and trial == "retry":
            continue
        result[key] = common + row[(prefix if stop else "") + key] + calls * count
    result["sieve"] += extra
    return result


def check(data):
    require(set(data) == {"sources", "months"} and data["sources"] == sources())
    require(tuple(data["months"]) == stow.basis.MONTHS)
    bases = stow.load()["months"]
    old = sieve.load()["months"]
    for month, row in data["months"].items():
        require(
            set(row)
            == {
                "products",
                "buyers",
                "multi",
                "seller",
                "central",
                "valid",
                "register",
                "pairs",
                "first",
                "second",
                "days",
                "price",
                *FEEDS,
                *("posts_" + k for k in ("price", *FEEDS)),
                *(
                    mode + "_" + k
                    for mode in ("price", "delta")
                    for k in ("miss_first", "miss_second", "lost_retry")
                ),
                *(
                    mode + "_" + k
                    for mode in TRIALS
                    for k in ("learn", "private", "poll", *FEEDS)
                ),
            }
        )
        require(all(type(n) is int and n >= 0 for n in row.values()))
        base = bases[month]
        catalog = old[month]["catalog"]
        for key in ("pairs", "first", "second", "products", "buyers"):
            require(row[key] == base[key])
        require(row["days"] == catalog["days"] and row["valid"] == catalog["valid"])
        require(row["seller"] == old[month]["five"]["required_reuse"]["carts"])
        require(
            row["sieve"] == base["five_16"] and row["posts_sieve"] == base["posts_five"]
        )
        require(
            row["normal_poll"] == base["reads_16"]
            and row["register"] == base["register_16"]
        )
        require(row["central"] <= row["seller"] and row["delta_miss_first"] == 0)
        require(row["price"] <= row["delta"] and row["normal_learn"] <= base["learn"])
        require(
            row["posts_sieve"]
            <= row["posts_hybrid"]
            <= row["posts_rank"]
            <= row["posts_pair"]
        )
        for k in FEEDS:
            require(row["normal_" + k] <= row["retry_" + k] <= row[k])
        for trial in TRIALS:
            require(row[trial + "_private"] <= row[trial + "_learn"])
        for method in ("price", "delta"):
            require(
                row[method + "_lost_retry"]
                <= row[method + "_miss_second"]
                <= row["second"]
            )


def load():
    require(digest(OUT) == PIN)
    data = json.loads(OUT.read_text(), object_pairs_hook=unique)
    check(data)
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cosmetics", type=Path)
    args = parser.parse_args()
    data = load()
    if args.cosmetics:
        require(data == build(args.cosmetics))
    row = totals(data)
    print(row)
    for calls in (1, 3):
        base = costs(row, calls)
        for model in ("poll", "delta", "pair", "rank", "hybrid"):
            print(
                calls,
                model,
                "10x and 100x headroom",
                *(base[model] // factor - base["sieve"] for factor in (10, 100)),
            )
        for pct in (1, 5, 10):
            additional = ((row["valid"] - row["seller"]) * pct + 99) // 100
            print(
                calls,
                "extra checks",
                pct,
                additional,
                costs(row, calls, extra=calls * additional)["sieve"],
            )
        for trial in TRIALS:
            for stop in (False, True):
                for known in (False, True):
                    print(
                        calls,
                        trial,
                        stop,
                        known,
                        costs(row, calls, trial, stop, known=known),
                    )


if __name__ == "__main__":
    main()
