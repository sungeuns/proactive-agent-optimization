"""Rehearse merchant edits per promotion or SKU on pinned PromoFull observations."""

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

from tools.sale_times import require, unique

from . import lantern_window_edges as e

w = e.w
OUT = w.OUT.with_name("lantern-board-history.json")
PLAN = w.PLAN.with_name("lantern-board-history-plan.ko.md")
LIMIT_PLAN = w.PLAN.with_name("lantern-board-history-limit-plan.ko.md")
PIN = "6833ce01cc1c2f9e1a371fec7c297ebcf7609be344d362f43e2835e521fda885"
WINDOW = (
    "full",
    "fresh",
    "own",
    "new_on_existing_sku",
    "multiple_adds",
    "multiple_active",
    "active_uniform_max_100",
    "events",
)
EVENT = (
    "action",
    "prior_size",
    "size",
    "added",
    "lost",
    "uniform",
    "single_active_added",
    "count",
)
ACTIONS = ("first", "revise", "elapsed", "missing")
CAPS = (1, 10, 100, 442)
BANDS = ("1", "2-9", "10-99", "100-442", "443+")
STATS = (
    "notices",
    "links",
    "added",
    "lost",
    "single_active_added",
    "uniform",
    "uniform_added",
    "uniform_single_active_added",
)


def sources():
    return {p.name: w.digest(p) for p in (PLAN, LIMIT_PLAN, e.OUT, Path(e.__file__))}


def own(body):
    """Retain the campaign wrapper and every field of this item's ordered clauses."""
    start, end, row = body
    outer = row.copy()
    column = "groups" if "groups" in row else "promotionitems"
    root = json.loads(outer[column], object_pairs_hook=unique)
    group = root.get("group", root)
    parent = group.get("promotionitems", group)
    key = "promotionitem" if "promotionitem" in parent else "item"
    items = parent[key]
    if not isinstance(items, list):
        items = [items]
    parent[key] = []
    outer[column] = root
    by_code = defaultdict(list)
    for item in items:
        code = item.pop("itemcode")
        require(isinstance(code, str) and code.isdecimal())
        by_code[code].append(json.dumps(item, sort_keys=True))
    require(by_code)
    same = len(items) == len(by_code) and len({v[0] for v in by_code.values()}) == 1
    return (start, end, json.dumps(outer, sort_keys=True)), dict(by_code), int(same)


def compare(before, after, stamp):
    _, old, past = before
    _, now, current = after
    changes = e.delta(past, current)
    require(changes == e.delta(before[0], after[0]) and e.delta(old, now) <= changes)
    full, own_edits, gains = set(), set(), Counter()
    active = Counter(code for values in now.values() for code in values)
    seen = set().union(*old.values())
    events = Counter()
    pool = sum(
        own(current[k])[2] for k in current.keys() - changes if len(now[k]) <= 100
    )
    for k in changes:
        prev = old.get(k, set())
        cur = now.get(k, set())
        added = cur - prev
        shared = prev & cur
        gains.update(added)
        full.update(prev | cur)
        own_edits.update(prev ^ cur)
        if not cur:
            action = "elapsed" if past[k][1] <= stamp else "missing"
            same = 0
        else:
            action = "first" if not prev else "revise"
            common, items, same = own(current[k])
            require(cur == items.keys())
            pool += int(same and len(cur) <= 100)
            if shared:
                base, prior, _ = own(past[k])
                require(prev == prior.keys())
                if base != common:
                    own_edits.update(shared)
                else:
                    own_edits.update(s for s in shared if items[s] != prior[s])
        events[
            action,
            len(prev),
            len(cur),
            len(added),
            len(prev - cur),
            same,
            sum(active[s] == 1 for s in added),
        ] += 1
    return [
        len(full),
        len(gains),
        len(own_edits),
        len(seen & gains.keys()),
        sum(n > 1 for n in gains.values()),
        sum(active[s] > 1 for s in gains),
        pool,
        [[*k, count] for k, count in sorted(events.items())],
    ]


def band(n):
    return BANDS[sum(n > cut for cut in (1, 9, 99, 442))]


def blank():
    return Counter(dict.fromkeys(STATS, 0))


def limits(rows, mode):
    """Bounds for one day's public digest. Count only unambiguous new links."""
    require(mode in ("first", "both", "all_active"))
    bounds = {
        cap: Counter(writes=0, low=0, high=0, by_add_low=0, by_add_high=0)
        for cap in ("1", "10", "100", "all")
    }
    occupied = peak = 0
    for row in rows:
        entries = []
        for action, _, cur, add, _, same, single, count in row[-1]:
            if (mode != "first" or action == "first") and same and cur <= 100 and add:
                entries.extend([(add, single)] * count)
        if mode == "all_active":
            require(row[-2] >= len(entries))
            entries.extend([(0, 0)] * (row[-2] - len(entries)))
        if not entries:
            continue
        occupied += 1
        peak = max(peak, len(entries))
        ascending = sorted(single for _, single in entries)
        descending = ascending[::-1]
        by_add_low = [v for _, v in sorted(entries, key=lambda t: (-t[0], t[1]))]
        by_add_high = [v for _, v in sorted(entries, reverse=True)]
        for cap, result in bounds.items():
            n = len(entries) if cap == "all" else min(len(entries), int(cap))
            result.update(
                writes=n,
                low=sum(ascending[:n]),
                high=sum(descending[:n]),
                by_add_low=sum(by_add_low[:n]),
                by_add_high=sum(by_add_high[:n]),
            )
    return {"occupied": occupied, "peak": peak, "slots": bounds}


def summarize(rows):
    totals = Counter(dict.fromkeys(WINDOW[:-1], 0))
    actions = {k: blank() for k in ACTIONS}
    sizes = {k: {name: blank() for name in BANDS} for k in ACTIONS[:2]}
    limited = {str(n): blank() for n in CAPS}
    parts = Counter(dict.fromkeys(map(str, CAPS), 0))
    writes = Counter(fewer=0, more=0, equal=0, unchanged=0)
    peak = 0
    for r in rows:
        full, fresh, own_count, prior, several, multiple, pool, events = r
        require(all(type(i) is int and i >= 0 for i in r[:-1]))
        require(full >= own_count >= fresh >= multiple >= several and fresh >= prior)
        require(
            events == sorted(events)
            and len({tuple(t[:-1]) for t in events}) == len(events)
        )
        n = new = solo = qualifying = 0
        for t in events:
            action, prev, cur, add, drop, same, only, count = t
            require(all(type(i) is int and i >= 0 for i in t[1:]))
            require(action in ACTIONS and count and same <= 1 and only <= add)
            require(prev - drop == cur - add >= 0)
            require(
                bool(cur) == (action in ACTIONS[:2])
                and bool(prev) == (action != "first")
            )
            require(not same or cur > 0)
            n += count
            new += count * add
            solo += count * only
            qualifying += count * same * (cur <= 100)
            stats = dict(
                zip(
                    STATS,
                    (
                        count * v
                        for v in (
                            1,
                            cur,
                            add,
                            drop,
                            only,
                            same,
                            same * add,
                            same * only,
                        )
                    ),
                    strict=True,
                )
            )
            actions[action].update(stats)
            if cur:
                peak = max(peak, cur)
                sizes[action][band(cur)].update(stats)
            for cap in CAPS:
                if 0 < cur <= cap:
                    limited[str(cap)].update(stats)
                parts[str(cap)] += count * ((max(prev, cur) + cap - 1) // cap)
        require(solo == fresh - multiple and new >= fresh + several)
        require(bool(new - fresh) == bool(several))
        require(bool(n) == bool(full))
        require(qualifying <= pool)
        writes[
            "unchanged"
            if not n
            else "fewer"
            if n < own_count
            else "more"
            if n > own_count
            else "equal"
        ] += 1
        totals.update(dict(zip(WINDOW[:-1], r[:-1], strict=True)))
    digest = {mode: limits(rows, mode) for mode in ("first", "both", "all_active")}
    require(
        digest["both"]["slots"]["all"]["high"]
        == digest["all_active"]["slots"]["all"]["high"]
        == limited["100"]["uniform_single_active_added"]
    )
    return {
        "windows": len(rows),
        "totals": totals,
        "writes_vs_own": writes,
        "actions": actions,
        "sizes": sizes,
        "limited": limited,
        "split_writes": parts,
        "peak": peak,
        "digest": digest,
    }


def combine(all_rows):
    return {
        key: summarize(rows)
        for key, rows in [
            ("all", all_rows),
            ("large", [r for r in all_rows if r[0] > 1000]),
            ("ordinary", [r for r in all_rows if r[0] <= 1000]),
        ]
    }


def gather():
    manifest = w.h.verify(json.loads(w.h.OUT.read_bytes(), object_pairs_hook=unique))[
        "sellers"
    ]
    results = {}
    for seller in w.h.SELLERS:
        files = manifest[seller]["files"]
        chosen = {}
        for v in w.h.VERSIONS:
            name = f"{seller}-{v}.csv"
            require(w.digest(w.h.FOLDER / name) == files[name]["sha256"])
            chosen[files[name]["day"]] = name
        previous = last = None
        windows = {}
        for stamp, name in sorted(chosen.items()):
            day, states = e.snapshot(w.h.FOLDER / name, files[name])
            if previous is not None and (day - last).days == 1:
                windows[stamp] = sorted(
                    compare(previous[k], states[k], stamp)
                    for k in states.keys() & previous.keys()
                )
            previous, last = states, day
        results[seller] = {"windows": windows, "summary": summarize(e.flat(windows))}
    rows = [r for seller in results.values() for r in e.flat(seller["windows"])]
    return {
        "event": list(EVENT),
        "window": list(WINDOW),
        "sources": sources(),
        "license": "CC BY-NC-SA 3.0 IGO",
        "sellers": results,
        "summary": combine(rows),
    }


def signature(row):
    events = row[-1]
    return [
        *row[:2],
        sum(t[-1] for t in events),
        sum((t[3] + t[4]) * t[-1] for t in events if t[2]),
    ]


def check(data):
    base = e.load()
    require(data["event"] == list(EVENT) and data["window"] == list(WINDOW))
    require(data["sources"] == sources() and data["license"] == base["license"])
    require(data["sellers"].keys() == base["sellers"].keys())
    rows = []
    for key, record in data["sellers"].items():
        prior = base["sellers"][key]["windows"]
        windows = record["windows"]
        require(prior.keys() == windows.keys())
        records = e.flat(windows)
        require(summarize(records) == record["summary"])
        for stamp, values in windows.items():
            require(values == sorted(values))
            require(sorted(map(signature, values)) == [r[:4] for r in prior[stamp]])
        rows.extend(records)
    require(combine(rows) == data["summary"])
    return data


def load():
    require(w.digest(OUT) == PIN)
    return check(json.loads(OUT.read_bytes(), object_pairs_hook=unique))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    data = load()
    if parser.parse_args().replay:
        require(check(gather()) == data)
    for name, info in data["summary"].items():
        totals = info["totals"]
        notices = sum(v["notices"] for v in info["actions"].values())
        print(
            name,
            info["windows"],
            "windows,",
            totals["full"],
            "whole SKU edits,",
            totals["own"],
            "own SKU edits,",
            notices,
            "promotion edits",
        )


if __name__ == "__main__":
    main()
