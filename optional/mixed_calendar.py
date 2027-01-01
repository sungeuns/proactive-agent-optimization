"""Public and partial sale calendars. Only the first panel contains real notices."""

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import Path

from tools.sale_times import require, unique

from . import wake_early as early
from . import wake_history as grocery

panel = grocery.carry.base
groups = grocery.carry.groups
PLAN = early.ROOT / "research/mixed-calendar-plan.ko.md"
OUT = early.ROOT / "results/mixed-calendar.json"
PIN = "009d09393aeb6ffc884401a12d447ebe774108c4cb7d45bda47a20354dd0a282"
FIELDS = (
    "reads",
    "first",
    "episode",
    "ever",
    "unlistedFirst",
    "unlistedEpisode",
    "unlistedEver",
    "mixedEpisode",
    "mixedFirst",
    "mixedUnlisted",
    "silentEpisode",
)
CITY = ("even", "only", "opening", "reserve", "common", "fixed12", "fixed23")
RULES = (
    "even",
    "only",
    "opening",
    "spread",
    "prior",
    "reserve",
    "tie",
    "buffer",
    "hold",
    "localHold",
    "localBuffer",
)
SCENARIOS = {"exact": 0, "early": -1, "late": 1, "mix": None}
BUDGETS = (1, 2)


def hashkey(*parts):
    return hashlib.sha256(json.dumps(parts, separators=(",", ":")).encode()).digest()


def buckets(methods):
    return {k: Counter(dict.fromkeys(FIELDS, 0)) for k in methods}


def add(table, flags, goals, plans):
    # Goal shape is a bitset of all qualifying observations of one product.
    mixed = any(flags) and not all(flags)
    items = [(x & -x, panel.first_run(x), x) for x in goals]
    for name, selected in plans.items():
        row = table[name]
        row["reads"] += selected.bit_count()
        for (day, run, all_days), advertised in zip(items, flags, strict=True):
            first = bool(day & selected)
            hit = bool(run & selected)
            ever = bool(all_days & selected)
            row["first"] += first
            row["episode"] += hit
            row["ever"] += ever
            if not advertised:
                row["unlistedFirst"] += first
                row["unlistedEpisode"] += hit
                row["unlistedEver"] += ever
            if mixed:
                row["mixedEpisode"] += hit
                row["mixedFirst"] += first
                row["mixedUnlisted"] += hit and not advertised
            elif not any(flags):
                row["silentEpisode"] += hit


def expect(counts, flags, goals):
    counts.update(
        {"groups": 1, "eligible": sum(map(bool, goals)), "notices": sum(flags)}
    )
    without = [g for g, f in zip(goals, flags, strict=True) if not f]
    counts["unlistedEligible"] += sum(map(bool, without))
    if any(flags) and not all(flags):
        counts["mixed"] += 1
        counts["mixedUnlisted"] += sum(map(bool, without))
        counts["mixedEligible"] += sum(map(bool, goals))
    elif not any(flags):
        counts["silent"] += 1
        counts["silentEligible"] += sum(map(bool, goals))


def short_plans(elapsed, lead, common, budget):
    # The host sees each release date when it arrives. If the target is
    # still ahead, use the last release. A shared read includes all five.
    require(budget in BUDGETS and len(elapsed) == 3)

    def choose(target, last):
        if not target:
            return even
        # When a target first arrives on the final issue, take just that issue.
        first = early.due(elapsed, target) or 3
        clip = early.bit(first)
        if budget == 2 and first < 3:
            clip |= early.bit(3 if last else first + 1)
        return clip

    even = 2 if budget == 1 else 5
    return {
        "even": even,
        "only": early.bit(early.due(elapsed, lead)) if lead else 0,
        "opening": choose(lead, False),
        "reserve": choose(lead, True),
        "common": choose(common, False),
        "fixed12": 1 if budget == 1 else 3,
        "fixed23": 4 if budget == 1 else 6,
    }


def newly_observed(day, page):
    amounts = defaultdict(set)
    for (branch, sku, start), offers in page.products.items():
        if day < start <= page.day:
            amounts[branch, sku].update(offers.values())
    return {k for k, v in amounts.items() if len(v) == 1}


def autumn(series):
    first = series[0]
    later = series[1:]
    elapsed = [(p.day - first.day).days for p in later]
    starts = defaultdict(list)
    for (branch, item, start), values in first.products.items():
        if start > first.day and len(values) == 1:
            starts[branch, item].append((start - first.day).days)
    announced = {k: v[0] for k, v in starts.items() if len(v) == 1}
    calendar = Counter(announced.values())
    common = min(calendar, key=lambda t: (-calendar[t], t)) if calendar else None
    active = set(early.active(first))
    by_store = defaultdict(list)
    for branch, item in sorted(active | set(announced)):
        by_store[branch].append(item)
    tables = {str(n): buckets(CITY) for n in BUDGETS}
    stats = Counter()
    live = [newly_observed(first.day, p) for p in later]
    for branch, ids in by_store.items():
        ids.sort(key=lambda i: hashkey("calendar", str(first.day), branch, i))
        for pos in range(0, len(ids) - 4, 5):
            keys = [(branch, i) for i in ids[pos : pos + 5]]
            goals = [
                early.mask(i for i, values in enumerate(live, 1) if k in values)
                for k in keys
            ]
            flags = [k in announced for k in keys]
            expect(stats, flags, goals)
            own = Counter(announced[k] for k in keys if k in announced)
            lead = min(own, key=lambda t: (-own[t], t)) if own else None
            for n in BUDGETS:
                add(tables[str(n)], flags, goals, short_plans(elapsed, lead, common, n))
    return {
        "commonLead": common,
        "elapsed": elapsed,
        "sources": len(active | set(announced)),
        "advertised": len(announced),
        "population": stats,
        "methods": tables,
    }


def city(folder):
    pages = []
    for name in early.notice.launch.FILES:
        snap, prices = early.notice.launch.agenda.bulletin(folder / name)
        clean = {k: v for k, v in snap.offers.items() if k not in snap.blocked}
        pages.append(early.notice.page(snap.day, clean, prices))
    require(early.notice.collect(pages) == early.source()["units"])
    return {str(p.day): autumn(pages[i : i + 4]) for i, p in enumerate(pages[:3])}


def previous(weights):
    totals = panel.coverage(weights)
    return {x: totals[x] for n in BUDGETS for x in groups.PLANS[n]}


def chooser(history):
    # The only inputs are earlier months' common-date counts and the local
    # subset of actually disclosed windows, including any shifted dates.
    anchor = max(groups.PLANS[1], key=history.get)

    @lru_cache(maxsize=65536)
    def solve(spans, budget):
        every = groups.PLANS[budget]
        current = every[0]
        starts = tuple(s & -s for s in spans)

        def score(plan):
            return sum(bool(s & plan) for s in spans), sum(
                bool(t & plan) for t in starts
            )

        rank = {p: score(p) for p in every}
        spread = max(every, key=rank.get)
        opening = max(every, key=lambda p: rank[p][1])
        prior = max(every, key=history.get)
        reserve = max(
            (p for p in every if p & anchor), key=lambda p: (rank[p], history[p])
        )
        tie = max(every, key=lambda p: (rank[p], history[p]))
        # Exploratory protection against the sale opening a day late.
        delayed = tuple((s << 1) & panel.FULL for s in spans)

        def guard(plan):
            a, b = rank[plan]
            c = sum(bool(s & plan) for s in delayed)
            d = sum(bool((s & -s) & plan) for s in delayed)
            return (a + c, b + d, history[plan]), (a, c, b + d, history[plan])

        options = {p: guard(p) for p in every}
        buffer = max(every, key=lambda p: options[p][0])
        hold = max(every, key=lambda p: options[p][1])
        # Spend fewer reads only when they cannot improve coverage or start hits.
        need = spread if spans else 0
        if budget == 2 and spans:
            single = solve(spans, 1)["spread"]
            if score(single) == rank[spread]:
                need = single
        return {
            "even": current,
            "only": need,
            "opening": opening,
            "spread": spread,
            "prior": prior,
            "reserve": reserve,
            "tie": tie,
            "buffer": buffer,
            "hold": hold,
            "localHold": max(every, key=lambda p: options[p][1][:-1]),
            "localBuffer": max(every, key=lambda p: options[p][0][:-1]),
        }

    return solve


def announce(runs, flags, delta):
    spans = []
    offsets = delta if isinstance(delta, tuple) else (delta,) * len(runs)
    for run, flag, offset in zip(runs, flags, offsets, strict=True):
        if run and flag:
            adjusted = (run << offset) & panel.FULL if offset >= 0 else run >> -offset
            if adjusted:
                spans.append(adjusted)
    return tuple(sorted(spans))


def sample(month, weights):
    catalog, days = grocery.load(month)
    counts = Counter()
    records = Counter()
    policies = {case: {str(n): buckets(RULES) for n in BUDGETS} for case in SCENARIOS}
    past = previous(weights)
    solve = chooser(past)
    anchors = {
        str(n): [
            t for t in groups.DATES if early.bit(t) & max(groups.PLANS[n], key=past.get)
        ]
        for n in BUDGETS
    }
    for batch in groups.assign(month, catalog, days[0]):
        goals = [
            panel.series(days[0][k], [d.get(k) for d in days[1:]])[0] for k, _ in batch
        ]
        runs = [panel.first_run(g) for g in goals]
        records.update(runs)
        flags = [
            enabled and bool(goal)
            for (_, enabled), goal in zip(batch, goals, strict=True)
        ]
        expect(counts, flags, goals)
        for case, delta in SCENARIOS.items():
            if delta is None:
                delta = tuple(
                    -(hashkey("slip", month, catalog[k])[-1] & 1) for k, _ in batch
                )
            spans = announce(runs, flags, delta)
            for n in BUDGETS:
                selected = solve(spans, n)
                add(policies[case][str(n)], flags, goals, selected)
    weights.update(records)
    solve.cache_clear()
    return {"population": counts, "methods": policies, "priorDates": anchors}


def totals(months):
    counts = Counter()
    policies = {case: {str(n): buckets(RULES) for n in BUDGETS} for case in SCENARIOS}
    for month in months:
        counts.update(month["population"])
        for case, t in policies.items():
            for n, methods in t.items():
                for mode, row in methods.items():
                    row.update(month["methods"][case][n][mode])
    return {"population": counts, "methods": policies}


def build(folder):
    weights = Counter()
    records = {}
    for m in sorted(grocery.SOURCES):
        records[m] = sample(m, weights)
        print(m, records[m]["population"], flush=True)
    return {
        "plan": early.notice.digest(PLAN),
        "months": records,
        "city": city(folder),
        "tested": totals(list(records.values())[1:]),
        "all": totals(records.values()),
    }


def check_rows(pop, table, n, rules):
    require(set(table) == set(rules))
    require(all(type(v) is int and v >= 0 for v in pop.values()))
    require(pop["groups"] >= pop["mixed"] + pop["silent"])
    require(pop["groups"] * 5 >= max(pop["eligible"], pop["notices"]))
    require(pop["eligible"] >= pop["mixedEligible"] + pop["silentEligible"])
    require(pop["unlistedEligible"] == pop["mixedUnlisted"] + pop["silentEligible"])
    for rule, row in table.items():
        require(set(row) == set(FIELDS))
        require(all(type(v) is int and v >= 0 for v in row.values()))
        require(row["reads"] <= n * pop["groups"])
        if rule != "only" and (
            rules == RULES or rule.startswith("fixed") or rule == "even"
        ):
            require(row["reads"] == n * pop["groups"])
        require(row["first"] <= row["episode"] <= row["ever"] <= pop["eligible"])
        require(
            row["unlistedFirst"]
            <= row["unlistedEpisode"]
            <= row["unlistedEver"]
            <= pop["unlistedEligible"]
        )
        require(
            0
            <= row["first"] - row["unlistedFirst"]
            <= row["episode"] - row["unlistedEpisode"]
            <= row["ever"] - row["unlistedEver"]
            <= pop["eligible"] - pop["unlistedEligible"]
        )
        require(row["mixedFirst"] <= min(row["first"], row["mixedEpisode"]))
        require(row["mixedUnlisted"] <= row["mixedEpisode"] <= pop["mixedEligible"])
        require(row["mixedUnlisted"] <= pop["mixedUnlisted"])
        require(row["silentEpisode"] <= pop["silentEligible"])
        require(row["mixedUnlisted"] + row["silentEpisode"] == row["unlistedEpisode"])
        require(row["mixedEpisode"] + row["silentEpisode"] <= row["episode"])


def read(path):
    return json.loads(path.read_bytes(), object_pairs_hook=unique)


def validate(data):
    require(early.notice.digest(PLAN) == data["plan"])
    require(early.notice.digest(grocery.OUT) == grocery.PIN)
    reference = read(grocery.OUT)["months"]
    require(set(data["city"]) == {"2026-09-27", "2026-10-03", "2026-10-04"})
    for record in data["city"].values():
        pop = record["population"]
        require(pop["notices"] <= record["advertised"] <= record["sources"])
        require(5 * pop["groups"] <= record["sources"])
        for n in BUDGETS:
            check_rows(pop, record["methods"][str(n)], n, CITY)
    months = sorted(grocery.SOURCES)
    require(sorted(data["months"]) == months)
    for month in months:
        record = data["months"][month]
        pop = record["population"]
        require(pop["notices"] + pop["unlistedEligible"] == pop["eligible"])
        for field in ("groups", "eligible"):
            require(pop[field] == reference[month][field])
        methods = record["methods"]
        require(set(methods) == set(SCENARIOS))
        for n in BUDGETS:
            key = str(n)
            days = record["priorDates"][key]
            require(sorted(set(days)) == days and len(days) == n)
            require(all(day in groups.DATES for day in days))
            exact = methods["exact"][key]
            require(exact["prior"]["episode"] <= reference[month]["best"][key])
            for scenario in methods.values():
                table = scenario[key]
                check_rows(pop, table, n, RULES)
                for rule in ("even", "prior"):
                    require(table[rule] == exact[rule])
            for name in ("only", "tie", "hold", "localHold"):
                fields = (
                    ("Episode",)
                    if name in ("hold", "localHold")
                    else ("Episode", "First")
                )
                for field in fields:
                    listed = {
                        exact[k][field.lower()] - exact[k]["unlisted" + field]
                        for k in (name, "spread")
                    }
                    require(len(listed) == 1)
    require(data["tested"] == totals(data["months"][m] for m in months[1:]))
    require(data["all"] == totals(data["months"].values()))
    return data


def encoded(data):
    return (
        json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    ).encode()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    for flag in ("record", "replay"):
        group.add_argument("--" + flag, type=Path, metavar="AUTUMN")
    args = parser.parse_args()
    if args.record:
        OUT.write_bytes(encoded(validate(build(args.record))))
    else:
        require(early.notice.digest(OUT) == PIN)
    data = validate(read(OUT))
    if args.replay:
        require(encoded(validate(build(args.replay))) == OUT.read_bytes())
    print("Mixed calendar", early.notice.digest(OUT), data["tested"]["population"])


if __name__ == "__main__":
    main()
