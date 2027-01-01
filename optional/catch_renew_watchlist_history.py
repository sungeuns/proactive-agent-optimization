"""Count past-only seller publication coverage and two explicit hindsight controls."""

import argparse
from bisect import bisect_right
from collections import Counter, defaultdict, deque
from dataclasses import dataclass, field
from datetime import date
from hashlib import sha256
from pathlib import Path

from . import catch_renew_cartlink_history as prior
from .catch_renew_cartlink_history import DAY, WEEK, source

PLAN = prior.PLAN.with_name("catch-renew-watchlist-history-plan.ko.md")
PLAN_PIN = "fd6aee3469714760b672672359ef3cf183c513bf68fd2cb40f9f07636fdd80ef"
OUT = prior.OUT.with_name("catch-renew-watchlist-history.json")
PIN = "1ee5a281c752d37bcd65b3e262cd0b36fda5de52dc44e9786d2d3ab8edb624ad"
SIZES = (100, 200, 500, 1000, 2000, 5000, 10000, 20000)
PAST = ("week", "day", "declines", "shuffle")
FUTURE = ("calendar", "oracle")
POLICIES = (*PAST, *FUTURE)


def need(ok):
    if not ok:
        raise ValueError("watchlist history totals or input mismatch")


@dataclass
class Journal:
    views: Counter = field(default_factory=Counter)
    drops: Counter = field(default_factory=Counter)
    crossings: Counter = field(default_factory=Counter)


def collect(stream, days, track=None):
    """Daily per-product counts in RAM only. Drop account keys before publication replay."""
    diary = [Journal() for _ in range(days)]
    audit = Counter()
    watches = defaultdict(dict)
    deadline = deque()
    previous = {}
    last = -1
    for now, batch in stream:
        need(last < now < days * DAY)
        last = now
        while deadline and deadline[0][0] <= now - WEEK:
            t, sku, user = deadline.popleft()
            if watches[sku].get(user, (None,))[0] == t:
                del watches[sku][user]
        today = diary[now // DAY]
        prices, personal, attempts, closing = {}, {}, {}, set()
        for kind, sku, user, price in batch:
            audit[kind] += 1
            pair = sku, user
            if kind == "view":
                if price > 0:
                    today.views[sku] += 1
                if prices.setdefault(sku, price) != price:
                    prices[sku] = 0
                if personal.setdefault(pair, price) != price:
                    personal[pair] = 0
            elif kind == "cart":
                if attempts.setdefault(pair, price) != price:
                    attempts[pair] = 0
            else:
                need(kind in ("purchase", "remove_from_cart"))
                closing.add(pair)
        for sku, user in closing:
            watches[sku].pop(user, None)
        for (sku, user), price in attempts.items():
            if price == 0:
                watches[sku].pop(user, None)
        new = {}
        for sku, price in prices.items():
            t, old = previous.get(sku, (-1, 0))
            previous[sku] = now, price
            if not (0 < price < old and now - t <= DAY):
                continue
            today.drops[sku] += 1
            new[sku] = 0
            if now >= WEEK:
                audit["drops"] += 1
            for user, (start, base) in list(watches[sku].items()):
                if not old * 100 > base * 95 >= price * 100:
                    continue
                del watches[sku][user]
                if now < WEEK:
                    audit["viewWarmup"] += 1
                elif (sku, user) in personal:
                    audit["sameSecondView"] += 1
                else:
                    today.crossings[sku, start // DAY, prior.period(now - start)] += 1
                    new[sku] += 1
        if track is not None and prices:
            track.update(now, prices, new)
        for (sku, user), base in personal.items():
            if base and (sku, user) not in closing:
                watches[sku][user] = now, base
                deadline.append((now, sku, user))
                audit["viewStarts"] += 1
            else:
                watches[sku].pop(user, None)
    return diary, audit


def ranks(keys):
    return {sku: i for i, sku in enumerate(keys, 1)}


def order(diary, d, shuffled):
    views, drops = Counter(), Counter()
    for j in diary[max(0, d - 7) : d]:
        views.update(j.views)
        drops.update(j.drops)
    yesterday = diary[d - 1].views if d else Counter()
    out = {}
    for label, counts in zip(PAST[:3], (views, yesterday, drops), strict=True):
        out[label] = ranks(sorted(views, key=lambda k: (-counts[k], k)))
    for key in views:
        if key not in shuffled:
            shuffled[key] = sha256(f"Watchlist375/{key}".encode()).digest()
    out["shuffle"] = ranks(sorted(views, key=shuffled.__getitem__))
    return out


def hindsight(today, week):
    # Calendar admits previously unseen products, after those with past views.
    traffic = Counter()
    for (key, _, _), count in today.crossings.items():
        traffic[key] += count
    return {
        "calendar": ranks(
            sorted(today.drops, key=lambda k: (week.get(k, len(week) + 1), k))
        ),
        "oracle": ranks(sorted(traffic, key=lambda k: (-traffic[k], k))),
    }


def increment(grid, field, start, count):
    if start is None:
        return
    for n in SIZES:
        if start <= n:
            grid[str(n)][field] += count
    grid["all"][field] += count


def publish(name, diary):
    cohort = source.cohort(name)
    groups = {}
    shuffled = {}
    history = deque(maxlen=8)
    for d, today in enumerate(diary):
        row = order(diary, d, shuffled)
        row.update(hindsight(today, row["week"]))
        history.append(row)
        if d < 7:
            continue
        tag = cohort(d * DAY)
        if tag not in groups:
            groups[tag] = {
                "audit": Counter(),
                "policies": {
                    label: {k: Counter() for k in [*map(str, SIZES), "all"]}
                    for label in POLICIES
                },
            }
        group = groups[tag]
        audit = group["audit"]
        audit["days"] += 1
        for label, rank in row.items():
            grid = group["policies"][label]
            before = history[-2][label]
            # Number retained in top n is the cumulative count of pairs
            # whose worse rank is at most n.
            shared = sorted(max(v, before[k]) for k, v in rank.items() if k in before)
            for size, bucket in grid.items():
                n = max(len(rank), len(before)) if size == "all" else int(size)
                bucket["published"] += min(n, len(rank))
                bucket["insertions"] += min(n, len(rank)) - bisect_right(shared, n)
        for (sku, entered, age), count in today.crossings.items():
            need(0 <= d - entered <= 7 and sku in today.drops)
            audit["events"] += count
            audit["age." + age] += count
            w = row["week"].get(sku)
            segment = "new" if w is None else "tail" if w > 100 else "head"
            audit[segment] += count
            for label, rank in row.items():
                grid = group["policies"][label]
                at_drop = rank.get(sku)
                at_entry = history[entered - d - 1][label].get(sku)
                increment(grid, "registration", at_entry, count)
                increment(grid, "drop", at_drop, count)
                if at_entry is None or at_drop is None:
                    continue
                peak = max(at_entry, at_drop)
                increment(grid, "both", peak, count)
                increment(grid, segment, peak, count)
                peak_all = [
                    history[j - d - 1][label].get(sku) for j in range(entered, d + 1)
                ]
                if None not in peak_all:
                    increment(grid, "continuous", max(peak_all), count)
    return groups


def generate(folder):
    from . import catch_renew_watchlist_history_budget as budget
    from . import catch_renew_watchlist_history_change as change

    files = {}

    def sheet(plan):
        return {
            "credit": source.CREDIT,
            "plan": plan,
            "inputs": source.FILES,
            "files": files,
            "markets": {},
        }

    doc, rotation = sheet(PLAN_PIN), sheet(change.PLAN_PIN)
    costs = {"plan": budget.PLAN_PIN, "change": change.PIN, "markets": {}}
    for name, dates in source.DATES.items():
        a, b = map(date.fromisoformat, dates)
        days = (b - a).days + 1
        track = change.Track()
        diary, audit = collect(prior.timeline(folder, name, files), days, track)
        need(sum(d.crossings.total() for d in diary) == sum(r.hits for r in track.rows))
        doc["markets"][name] = {"audit": audit, "groups": publish(name, diary)}
        rotation["markets"][name] = {
            "audit": audit,
            "groups": change.evaluate(name, track.rows, days * DAY),
        }
        costs["markets"][name] = budget.evaluate(name, track.rows, days * DAY)
        del diary
    return doc, rotation, costs


SEGMENTS = ("new", "tail", "head")
GRID_FIELDS = (
    *SEGMENTS,
    "both",
    "drop",
    "continuous",
    "registration",
    "published",
    "insertions",
)


def verify_group(group, baseline):
    audit = Counter(group["audit"])
    views = Counter(baseline["view"])
    for k in ("events", "age.hour", "age.day", "age.week"):
        need(audit[k] == views[k])
    total = audit["events"]
    need(total == sum(audit[s] for s in SEGMENTS))
    policies = group["policies"]
    need(set(policies) == set(POLICIES))
    for label, grid in policies.items():
        need(set(grid) == {*map(str, SIZES), "all"})
        prev = Counter()
        for size in (*map(str, SIZES), "all"):
            row = Counter(grid[size])
            need(
                row.keys() <= set(GRID_FIELDS)
                and all(type(v) is int and v >= 0 for v in row.values())
            )
            need(
                row["continuous"]
                <= row["both"]
                <= min(row["registration"], row["drop"])
            )
            need(row["registration"] + row["drop"] - row["both"] <= total)
            need(row["both"] == sum(row[s] for s in SEGMENTS))
            need(all(row[s] <= audit[s] for s in SEGMENTS))
            need(row["insertions"] <= row["published"])
            if size != "all":
                need(row["published"] <= int(size) * audit["days"])
            need(all(prev[k] <= row[k] for k in GRID_FIELDS if k != "insertions"))
            need(row["drop"] <= policies["oracle"][size].get("drop", 0) <= total)
            if label in PAST:
                need(row["new"] == 0)
                ref = policies["week"][size]
                need(row["published"] == ref["published"])
            prev = row
        if label in PAST:
            need(grid["all"] == policies["week"]["all"])
            need(prev["drop"] == total - audit["new"])
        else:
            need(prev["drop"] == total)
    head = Counter(policies["week"]["100"])
    need(head["drop"] == audit["head"] and head["tail"] == 0)


def check():
    from . import catch_renew_watchlist_history_change as change

    need(sha256(PLAN.read_bytes()).hexdigest() == PLAN_PIN)
    data = prior.load(OUT, PIN)
    old = prior.check()
    need(data["plan"] == PLAN_PIN and data["credit"] == source.CREDIT)
    need(data["inputs"] == source.FILES and data["files"] == old["files"])
    need(data["markets"].keys() == old["markets"].keys())
    for name, ledger in data["markets"].items():
        before = old["markets"][name]
        audit = Counter(ledger["audit"])
        for k in (*prior.KINDS, "drops", "viewWarmup", "viewStarts"):
            need(audit[k] == before["audit"].get(k, 0))
        need(
            audit["sameSecondView"]
            == sum(
                g["view"].get("sameSecondView", 0) for g in before["cohorts"].values()
            )
        )
        a, b = map(date.fromisoformat, source.DATES[name])
        groups = ledger["groups"]
        need(groups.keys() == before["cohorts"].keys())
        need(sum(g["audit"]["days"] for g in groups.values()) == (b - a).days + 1 - 7)
        for label, group in groups.items():
            verify_group(group, before["cohorts"][label])
    return data, change.check(data)


def main():
    from . import catch_renew_watchlist_history_budget as budget

    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--raw", type=Path, metavar="REES46_DIR")
    folder = p.parse_args().raw
    data, rotation = check()
    costs = budget.check(rotation)
    if folder:
        need(generate(folder) == (data, rotation, costs))
    groups = data["markets"]["cosmetics"]["groups"].values()
    print("Daily slots", *SIZES, "all")
    for strategy in POLICIES:
        print(
            strategy,
            *(
                sum(g["policies"][strategy][s].get("both", 0) for g in groups)
                for s in (*map(str, SIZES), "all")
            ),
        )
    print("Recent drops with separate enrollment, 100 slots, held and observed again")
    staged = rotation["markets"]["cosmetics"]["groups"].values()
    for lag in ("60", "300", "900", "3600"):
        tab = sum((Counter(g["100"][lag]["events"]) for g in staged), Counter())
        print(lag, tab["held"], tab["observedAgain"])
    print(
        "Equal hourly row budgets, pages, seconds, held, expected under uniform phase"
    )
    for n, lag in ((1, 60), (5, 300), (15, 900), (60, 3600)):
        tab = sum(
            (
                Counter(g[str(n)][str(lag)])
                for g in costs["markets"]["cosmetics"].values()
            ),
            Counter(),
        )
        print(n, lag, tab["events"], round(tab["eventSeconds"] / lag, 1))


if __name__ == "__main__":
    main()
