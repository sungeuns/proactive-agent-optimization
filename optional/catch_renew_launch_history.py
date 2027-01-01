"""Measure 28-day small-catalog reach using prior-week merchant activity only."""

import argparse
import itertools
from collections import Counter, defaultdict
from datetime import date, timedelta
from hashlib import sha256
from pathlib import Path

from . import catch_renew_bulletin_history as bulletin
from .catch_renew_bulletin_history_replay import cohort_rows
from .catch_renew_bulletin_history_stream import collect
from .catch_renew_watchlist_history import DAY, WEEK, need, prior, source

PLAN = prior.PLAN.with_name("catch-renew-launch-history-plan.ko.md")
PLAN_PIN = "7f548dc80736171484d1a9301b2e2fcd65bd70550876196887e6057c486df7ed"
OUT = prior.OUT.with_name("catch-renew-launch-history.json")
PIN = "07975fc2e9b3a14cd344ce9d2d8c6a50a5afd84fe161bdf3847bf80c834da5e8"
SIZES = (1, 10, 30, 100, 300, 1000)
METHODS = ("purchase", "cart", "view", "blend", "random")
CADENCES = ("once", "weekly")
WEEKS = 4
TRIALS = 5
TRAIN = 2


def weekly_activity(stream, weeks):
    for now, batch in stream:
        stats = weeks[now // WEEK]
        for kind, sku, _, price in batch:
            if price > 0 and kind in ("view", "cart", "purchase"):
                stats[sku][kind] += 1
        yield now, batch


def rank(stats):
    """Use a single closed observation week. Fixed random order also breaks ties."""
    candidates = [sku for sku, c in stats.items() if c["view"]]
    candidates.sort(
        key=lambda sku: sha256(f"OfferWatchLaunch/379/{sku}".encode()).digest()
    )
    out = {"random": candidates[: max(SIZES)]}
    for kind in ("purchase", "cart", "view"):
        out[kind] = sorted(
            (s for s in candidates if stats[s][kind]), key=lambda s: -stats[s][kind]
        )[: max(SIZES)]
    out["blend"] = sorted(
        candidates, key=lambda s: -stats[s]["view"] * (1 + min(2, stats[s]["drops"]))
    )[: max(SIZES)]
    return out, set(candidates)


def split(name, data):
    """Only include watches entered at or after trial start, before a drop in that trial."""
    trials = [defaultdict(Counter) for _ in range(TRIALS)]
    audit = defaultdict(Counter)
    excluded = {"carryIn": 0, "tail": 0}
    for _, i, entered in cohort_rows(data, source.cohort(name), audit):
        row = data.rows[i]
        t = (row.start - WEEK) // (WEEKS * WEEK)
        need(t >= 0)
        if t >= TRIALS:
            excluded["tail"] += 1
            continue
        base = WEEK * (1 + t * WEEKS)
        if entered < base:
            excluded["carryIn"] += 1
            continue
        trials[t][row.sku][(entered - base) // WEEK, row.start - base] += 1
    return trials, audit, excluded


def score(events, masks, start):
    """A watch is covered only while the SKU stays selected without interruption."""
    weekly = [0] * WEEKS
    first = nov = lost = distinct = drops = 0
    for sku in set.union(*masks).intersection(events):
        moments = set()
        for (entry, when), n in events[sku].items():
            if sku not in masks[entry]:
                continue
            w = when // WEEK
            if any(sku not in masks[k] for k in range(entry + 1, w + 1)):
                lost += n
                continue
            moments.add(when)
            day = when // DAY + 1
            if not first or day < first:
                first = day
            weekly[w] += n
            if (start + timedelta(days=day - 1)).month == 11:
                nov += n
        distinct += bool(moments)
        drops += len(moments)
    return {
        "weekly": weekly,
        "firstDay": first,
        "november": nov,
        "lost": lost,
        "products": distinct,
        "moments": drops,
    }


def trial(events, weeks, t, start):
    # For the week starting at index k+1, we only look at the week indexed k.
    ordering, pool = rank(weeks[WEEKS * t])
    trajectory = [ordering] + [rank(weeks[WEEKS * t + j])[0] for j in range(1, WEEKS)]
    all_skus = set(events)
    result = {
        "start": start.isoformat(),
        "pool": len(pool),
        "inPool": sum(rows.total() for sku, rows in events.items() if sku in pool),
        "total": score(events, [all_skus] * WEEKS, start),
    }
    for cadence in CADENCES:
        result[cadence] = {}
        for method in METHODS:
            cells = result[cadence][method] = {}
            for size in SIZES:
                masks = [set(x[method][:size]) for x in trajectory]
                if cadence == "once":
                    masks = [masks[0]] * WEEKS
                cells[str(size)] = score(events, masks, start) | {
                    "sizes": [len(x) for x in masks],
                    "approvals": len(masks[0])
                    + sum(len(b - a) for a, b in itertools.pairwise(masks)),
                }
    return result


def replay(name, stream):
    start, last = map(date.fromisoformat, source.DATES[name])
    days = (last - start).days + 1
    need(TRIALS == (days - 7) // (7 * WEEKS))
    weeks = [defaultdict(Counter) for _ in range(days // 7 + 1)]
    data = collect(weekly_activity(stream, weeks), days)
    for row in data.rows:
        weeks[row.start // WEEK][row.sku]["drops"] += 1
    trials, audit, excluded = split(name, data)
    return {
        "excluded": excluded,
        "cohorts": audit,
        "trials": [
            trial(events, weeks, t, start + timedelta(weeks=1 + t * WEEKS))
            for t, events in enumerate(trials)
        ],
    }


def package(counts, markets):
    return {
        "credit": source.CREDIT,
        "files": counts,
        "inputs": source.FILES,
        "baseline": bulletin.PIN,
        "plan": PLAN_PIN,
        "markets": markets,
    }


def generate(folder):
    counts = {}
    markets = {
        name: replay(name, prior.timeline(folder, name, counts))
        for name in source.DATES
    }
    return package(counts, markets)


def hits(cell):
    return sum(cell["weekly"])


def check_score(row):
    need(len(row["weekly"]) == WEEKS)
    values = [
        *row["weekly"],
        row["lost"],
        row["moments"],
        row["products"],
        row["november"],
        row["firstDay"],
    ]
    need(all(type(v) is int and v >= 0 for v in values))
    need(row["products"] <= row["moments"] <= hits(row))
    need(row["november"] <= hits(row))
    if hits(row):
        week = next(i for i, n in enumerate(row["weekly"]) if n)
        need(week * 7 < row["firstDay"] <= week * 7 + 7 and row["products"] > 0)
    else:
        need(row["firstDay"] == 0)


def check_trial(row):
    total = row["total"]
    check_score(total)
    need(total["lost"] == 0 and 0 <= row["inPool"] <= hits(total))
    for cadence in CADENCES:
        need(set(row[cadence]) == set(METHODS))
        for method, cells in row[cadence].items():
            need(set(cells) == set(map(str, SIZES)))
            prev = [0] * WEEKS
            for size in SIZES:
                cell = cells[str(size)]
                check_score(cell)
                need(
                    all(
                        p <= v <= cap
                        for p, v, cap in zip(prev, cell["weekly"], total["weekly"])
                    )
                )
                prev = cell["weekly"]
                for key in ("november", "products", "moments"):
                    need(cell[key] <= total[key])
                need(hits(cell) + cell["lost"] <= hits(total))
                slots = cell["sizes"]
                need(len(slots) == WEEKS and all(0 <= n <= size for n in slots))
                need(slots[0] <= min(size, row["pool"]))
                need(max(slots) <= cell["approvals"] <= sum(slots))
                if method in ("random", "view", "blend"):
                    need(slots[0] == min(size, row["pool"]))
                if cadence == "once":
                    need(len(set(slots)) == 1 and cell["approvals"] == slots[0])
                    need(not cell["lost"] and hits(cell) <= row["inPool"])
                else:
                    fixed = row["once"][method][str(size)]
                    need(cell["weekly"][0] == fixed["weekly"][0])
                    need(slots[0] == fixed["sizes"][0])


def check():
    need(sha256(PLAN.read_bytes()).hexdigest() == PLAN_PIN)
    baseline = bulletin.check()
    doc = prior.load(OUT, PIN)
    need(doc == package(baseline["files"], doc["markets"]))
    need(doc["markets"].keys() == baseline["markets"].keys())
    for name, market in doc["markets"].items():
        audit = baseline["markets"][name]["cohorts"]
        need(market["cohorts"] == {k: v for k, v in audit.items() if v})
        trials = market["trials"]
        need(len(trials) == TRIALS)
        need(
            sum(hits(t["total"]) for t in trials) + sum(market["excluded"].values())
            == bulletin.total(audit)["enrolled"]
        )
        first = date.fromisoformat(source.DATES[name][0])
        for t, row in enumerate(trials):
            check_trial(row)
            need(row["start"] == (first + timedelta(weeks=1 + t * WEEKS)).isoformat())
    return doc


def summarize(trials, cadence, method, size):
    cells = [t[cadence][method][str(size)] for t in trials]
    weeks = [sum(x > 0 for x in row["weekly"]) for row in cells]
    return {
        "hits": sum(map(hits, cells)),
        "total": sum(hits(t["total"]) for t in trials),
        "approvals": sum(row["approvals"] for row in cells),
        "lost": sum(row["lost"] for row in cells),
        "november": sum(row["november"] for row in cells),
        "moments": sum(row["moments"] for row in cells),
        "weeks": sum(weeks),
        "repeated": sum(w >= 2 for w in weeks),
        "firstDays": [row["firstDay"] for row in cells],
        "counts": [hits(row) for row in cells],
    }


def choose(trials, cadence, size):
    """Fit with two windows only. Resolve ties by the fixed method order."""
    return max(
        METHODS[:-1], key=lambda m: summarize(trials[:TRAIN], cadence, m, size)["hits"]
    )


def expectation(trials, size):
    """Expected hits under one uniform draw per trial, without replacement."""
    return sum(
        t["inPool"] * min(t["pool"], size) / t["pool"] for t in trials if t["pool"]
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw", type=Path, metavar="REES46_DIR")
    args = parser.parse_args()
    doc = check()
    if args.raw:
        need(generate(args.raw) == doc)
    for name, market in doc["markets"].items():
        trials = market["trials"]
        print(name, "eligible within each 28d", [hits(t["total"]) for t in trials])
        print(
            "once uniform expected",
            [round(expectation(trials[TRAIN:], n), 2) for n in SIZES],
        )
        print(
            "cadence cap trainChoice laterHits laterEligible approvals lost moments activeWeeks repeated firstDays"
        )
        for cadence in CADENCES:
            for size in SIZES:
                method = choose(trials, cadence, size)
                late = summarize(trials[TRAIN:], cadence, method, size)
                print(
                    cadence,
                    size,
                    method if late["total"] else "-",
                    late["hits"],
                    late["total"],
                    late["approvals"],
                    late["lost"],
                    late["moments"],
                    late["weeks"],
                    late["repeated"],
                    late["firstDays"],
                )


if __name__ == "__main__":
    main()
