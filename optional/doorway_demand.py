"""Paired per-watch timing under per-tick public and isolated quote budgets."""

import argparse
import csv
import gzip
import json
from collections import Counter, defaultdict
from pathlib import Path

from tools.sale_times import require, unique

from . import signpost_demand as signpost
from .fold import digest

stow = signpost.stow
PLAN = signpost.PLAN.with_name("doorway-demand-plan.ko.md")
OUT = signpost.OUT.with_name("doorway-demand.json")
PIN = "ac36a1fe3c493bdc778798a4c7a722c2d31597b0f05873cb339af4702d611f7c"
BANDS = ("one", "two_to_four", "five_to_sixteen", "larger")
MODES = (
    "single",
    "native",
    "target30",
    "store30",
    "learn",
    "store30_learn",
    "stable",
    "document",
    "defer",
    "learn_doc",
)
LIMITS = {"one": (1, 1), "two": (2, 1), "open": (1, None), "two_open": (2, None)}
N = stow.anchor.N


def read(records):
    daily = [{} for _ in range(10)]
    slots = [{} for _ in range(N)]
    selected = {}
    people = defaultdict(dict)
    recent = defaultdict(set)
    for stamp, event, sku, _, _, _, raw, identity, _ in records:
        day = int(stamp[8:10])
        if day > 27 or event != "view" and not (day <= 10 and event == "purchase"):
            continue
        item = int(sku)
        if day <= 10:
            owner = int(identity)
            if owner not in selected:
                selected[owner] = (
                    stow.source.lead.pool.assignment("counter-participation", owner)[0]
                    < 10
                )
            if selected[owner]:
                visits = people[owner]
                visits[item] = visits.get(item, 0) | (
                    1024 if event == "purchase" else 1 << (day - 1)
                )
                if day == 10 and event == "view" and stamp[11:19] >= "23:30:00":
                    recent[owner].add(item)
        if event == "view":
            frame = (
                daily[day - 1]
                if day <= 10
                else slots[(day - 11) * 4 + int(stamp[11:13]) // 6]
            )
            stow.source.merge(frame, item, stow.source.lead.pool.cents(raw))
    groups = []
    for owner, items in people.items():
        enrolled = stow.enroll({owner: items}, daily)
        if enrolled:
            group = sorted(enrolled[0])
            groups.append(
                (group, bool(recent[owner]), any(i in recent[owner] for i, _ in group))
            )
    return groups, slots


def catalog(slots, items, free):
    result = {}
    for item in items:
        entry = [None] * len(slots)
        for t, _, key, total, *_ in stow.basis.announcements(
            slots, item, item in free, 0, 1
        ):
            unit = slots[t][item]
            low = signpost.booth.sieve.lower(unit, t, "required")
            entry[t] = (unit, low, key, total)
        result[item] = entry
    return result


def walk(paths, caps, gets, quota, switch, document):
    """switch is the first bulk tick or None. Unknown totals only affect charged quotes."""
    n = len(paths)
    size = len(paths[0])
    pending = set(range(n))
    found = [None] * n
    learned = {}
    start = next_quote = reads = carts = docs = 0
    for t in range(size):
        if not pending:
            break
        bulk = switch is not None and t >= switch
        fee = int(document and t == switch)
        docs += fee
        width = 16 if bulk else 1
        space = (gets - fee) * width
        if not space:
            continue
        # Two independent cyclic cursors prevent a fixed low code from taking every slot.
        order = sorted(pending, key=lambda i, start=start: (i - start) % n)
        chosen = order[:space]
        reads += (len(chosen) + width - 1) // width
        start = (chosen[-1] + 1) % n
        available = quota
        for i in sorted(chosen, key=lambda i, cursor=next_quote: (i - cursor) % n):
            row = paths[i][t]
            if row is None or row[1] > caps[i]:
                continue
            key = i, row[2]
            if key in learned and row[0] + learned[key] > caps[i]:
                continue
            if available == 0:
                break
            carts += 1
            if available is not None:
                available -= 1
            next_quote = (i + 1) % n
            total = row[3]
            if total <= caps[i]:
                found[i] = t
                pending.remove(i)
            else:
                learned[key] = total - row[0]
    return found, reads, docs, carts


def routes(n, store, target, gets):
    return {
        "single": (None, False),
        "native": (0, False),
        "target30": (0 if target else None, False),
        "store30": (0 if store else None, False),
        "learn": (1, False),
        "store30_learn": (0 if store else 1, False),
        "stable": (0, False),
        "document": (0, True),
        "defer": (0, True) if n > gets else (None, False),
        "learn_doc": (1, True),
    }


def paired(actual, baseline, oracle):
    gain = loss = 0
    for t, u, goal in zip(actual, baseline, oracle, strict=True):
        if goal is not None:
            gain += int(t == goal and u != goal)
            loss += int(t != goal and u == goal)
    return gain, loss


def metrics(run, oracle, single, learn):
    times, reads, docs, carts = run
    gain, loss = paired(times, single, oracle)
    gained, lost = paired(times, learn, oracle)
    exact = eventual = lag = 0
    for t, goal in zip(times, oracle, strict=True):
        if t is not None:
            require(goal is not None and goal <= t)
            eventual += 1
            exact += int(t == goal)
            lag += t - goal
    return {
        "reads": reads,
        "docs": docs,
        "carts": carts,
        "exact": exact,
        "eventual": eventual,
        "lag": lag,
        "gain": gain,
        "loss": loss,
        "learn_gain": gained,
        "learn_loss": lost,
    }


def tally(groups, slots, free):
    inventory = catalog(slots, {i for group, _, _ in groups for i, _ in group}, free)
    data = {}
    for group, store, target in groups:
        n = len(group)
        band = BANDS[int(n > 1) + int(n > 4) + int(n > 16)]
        if band not in data:
            data[band] = {
                "base": Counter(),
                **{name: {m: Counter() for m in MODES} for name in LIMITS},
            }
        table = data[band]
        paths = [inventory[i] for i, _ in group]
        caps = [cap for _, cap in group]
        goals = [
            next((t for t, r in enumerate(path) if r and r[3] <= cap), None)
            for path, cap in zip(paths, caps, strict=True)
        ]
        first = sum(t is not None for t in goals)
        table["base"].update(
            buyers=1,
            pairs=n,
            first=first,
            opening=goals.count(0),
            owners_first=int(first > 0),
            store_buyers=int(store),
            store_pairs=store * n,
            store_first=store * first,
            target_buyers=int(target),
            target_pairs=target * n,
            target_first=target * first,
        )
        cache = {}
        for name, (gets, quota) in LIMITS.items():
            by_mode = {}
            for m, (switch, document) in routes(n, store, target, gets).items():
                # Above either limit all remaining products fit. This equivalence saves repeated walks.
                width = min(n, gets)
                if n == 1 and not document:
                    switch = None
                key = (
                    gets if document else width,
                    None if n == 1 else quota,
                    switch,
                    document,
                )
                if key not in cache:
                    cache[key] = walk(paths, caps, gets, quota, switch, document)
                by_mode[m] = cache[key]
            for m, run in by_mode.items():
                table[name][m].update(
                    metrics(run, goals, by_mode["single"][0], by_mode["learn"][0])
                )
    return data


def monthly(root, month):
    file = root / (month + ".csv.gz")
    require(digest(file) == stow.source.lead.board.MONTHS[month])
    with gzip.open(file, "rt", newline="") as fp:
        reader = csv.reader(fp)
        require(next(reader) == stow.source.lead.pool.HEADER.split(","))
        groups, slots = read(reader)
    free = {
        i
        for group, _, _ in groups
        for i, _ in group
        if stow.source.lead.pool.assignment("unsignalled-products", i)[0] < 5
    }
    result = tally(groups, slots, free)
    print(
        month,
        [sum(r["one"][m]["exact"] for r in result.values()) for m in MODES],
        flush=True,
    )
    return result


def sources():
    return {
        p.name: digest(p)
        for p in (
            PLAN,
            signpost.OUT,
            Path(stow.__file__),
            Path(stow.basis.__file__),
            Path(signpost.booth.sieve.__file__),
        )
    }


def build(root):
    return {
        "sources": sources(),
        "months": {m: monthly(root, m) for m in stow.basis.MONTHS},
    }


def totals(data, band=None):
    require(band is None or band in BANDS)
    result = {
        "base": Counter(),
        **{name: {m: Counter() for m in MODES} for name in LIMITS},
    }
    for month in data["months"].values():
        for group, row in month.items():
            if band is not None and group != band:
                continue
            result["base"].update(row["base"])
            for k in LIMITS:
                for m in MODES:
                    result[k][m].update(row[k][m])
    return result


def check(data):
    require(set(data) == {"sources", "months"})
    require(data["sources"] == sources() and tuple(data["months"]) == stow.basis.MONTHS)
    prior = signpost.load()["months"]
    for name, month in data["months"].items():
        require(set(month) <= set(BANDS))
        for k in ("buyers", "pairs", "first"):
            require(
                sum(group["base"][k] for group in month.values())
                == prior[name]["store"]["1"][k]
            )
        for r in month.values():
            require(set(r) == {"base", *LIMITS})
            base = r["base"]
            require(
                set(base)
                == {
                    "buyers",
                    "pairs",
                    "first",
                    "opening",
                    "owners_first",
                    *(
                        f"{scope}_{key}"
                        for scope in ("store", "target")
                        for key in ("buyers", "pairs", "first")
                    ),
                }
            )
            require(all(type(v) is int and v >= 0 for v in base.values()))
            require(base["opening"] <= base["first"] <= base["pairs"])
            require(base["owners_first"] <= min(base["first"], base["buyers"]))
            for k in ("buyers", "pairs", "first"):
                require(base["target_" + k] <= base["store_" + k] <= base[k])
            for limit, (gets, quota) in LIMITS.items():
                x = r[limit]
                require(tuple(x) == MODES)
                require(x["stable"] == x["native"])
                require(x["document"]["docs"] == base["buyers"])
                for stats in x.values():
                    require(
                        set(stats)
                        == {
                            "reads",
                            "docs",
                            "carts",
                            "exact",
                            "eventual",
                            "lag",
                            "gain",
                            "loss",
                            "learn_gain",
                            "learn_loss",
                        }
                    )
                    require(all(type(v) is int and v >= 0 for v in stats.values()))
                    require(stats["exact"] <= stats["eventual"] <= base["first"])
                    delayed = stats["eventual"] - stats["exact"]
                    require(delayed <= stats["lag"] <= (N - 1) * delayed)
                    require(
                        stats["exact"]
                        == x["single"]["exact"] + stats["gain"] - stats["loss"]
                    )
                    require(
                        stats["exact"]
                        == x["learn"]["exact"]
                        + stats["learn_gain"]
                        - stats["learn_loss"]
                    )
                    require(stats["reads"] + stats["docs"] <= base["buyers"] * N * gets)
                    require(
                        stats["eventual"] <= stats["carts"]
                        and (
                            quota is None
                            or stats["carts"] <= base["buyers"] * N * quota
                        )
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
    result = totals(data)
    print(result["base"])
    for name in LIMITS:
        for method, stats in result[name].items():
            print(name, method, dict(stats))


if __name__ == "__main__":
    main()
