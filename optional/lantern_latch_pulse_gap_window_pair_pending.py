"""Replay a host-local reminder to refresh a missed public item. Offline only."""

import argparse
import hashlib
import json
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context

from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_window_pair_market as market
from . import lantern_latch_pulse_gap_window_pair_pace as pace

pair, q, s, p, b = pace.pair, pace.q, pace.s, pace.p, pace.b
PLAN = pair.PLAN.with_name(pair.STEM + "-pending-plan.ko.md")
FILE = pair.FILE.with_name(pair.STEM + "-pending.json")
PLAN_SHA = "a9ae79174635d2c01161a010376874a69249059f5f7d7d63d03b7b339455956e"
PIN = "dcdff03d98a25e7776ad8903db7cd1910546e01dc316973531817739d1dcf5b0"
SETS = {f: tuple(pair.YEARS) for f in pair.FUELS} | {"spot": market.MONTHS}
WIDTHS = (10, 5, 1)
TERMS = (
    "strict",
    "attempts",
    "writes",
    "fresh",
    "gained",
    "lost",
    "direct",
    "direct_attempts",
    "full",
    "full_attempts",
    "full_fresh",
    "direct_lost",
    "direct_gained",
    "backup",
)


def blank(count):
    return dict.fromkeys(
        (
            "weeks",
            "items",
            "target",
            "releases",
            "markers",
            "hourly",
            "three",
            "selective",
        ),
        0,
    ) | {
        "deliveries": {str(k): 0 for k in WIDTHS},
        "runs": {str(k): dict.fromkeys((*TERMS, "checks"), 0) for k in range(count)},
    }


def snapshot(at, i, first, paths, bounds, caps):
    return (
        at,
        0,
        *b.recovery(at, i, paths[i], bounds[i], caps[i]),
        s.down(at, i, first, q.LENGTH),
    )


def pending_stream(frames, first, second, paths, bounds, caps):
    """Store only deadlines at the host. An offline trace is indexed by time
    to simulate each wake-up. A live host needs at most one deadline per watch.
    """
    public, pending = [], []
    flags = defaultdict(list)
    writes = fresh = 0
    for at, _, items in frames:
        for item in items:
            i, _, firm, *_ = item
            backup = s.down(at, i, first, q.LENGTH)
            missed = backup and s.down(at, i, second, q.LENGTH)
            if not missed:
                public.append((at, 1, *item, backup))
            if missed or at + 1000 + 3630 >= firm:
                flags[i].append(at)
                writes += 1
    if flags:
        for i, at, _ in pair.returns(first, second, q.LENGTH):
            # A simultaneous publication cannot cause the preceding return.
            times = flags.get(i, ())
            j = bisect_left(times, at)
            if j and at < times[j - 1] + pair.HISTORY:
                fresh += 1
                pending.append(snapshot(at, i, first, paths, bounds, caps))
    return public, pending, writes, fresh


def evaluate(public, pending, full, args):
    def play(more):
        return pair.score(sorted(public + more, key=lambda z: z[:2]), *args)

    direct, live = play([])
    complete, reference = play(full)
    limited, hits = play(pending)
    return {
        "strict": len(hits),
        "attempts": limited["attempts"],
        "backup": limited["backup"],
        "gained": len(hits - reference),
        "lost": len(reference - hits),
        "direct": len(live),
        "direct_attempts": direct["attempts"],
        "full": len(reference),
        "full_attempts": complete["attempts"],
        "direct_lost": len(reference - live),
        "direct_gained": len(live - reference),
    }


def week(row, edits, anchors, opening, year, block, w):
    n = len(anchors)
    bounds = [(v - 22, v - 18) for v in anchors]
    caps = [v - 20 for v in anchors]
    ends, target = p.ledger(edits, caps, opening)
    row["target"] += len(target)
    row["weeks"] += 1
    row["items"] += n
    raw = [(t * 1000, i, x, y) for t, i, x, y in edits]
    groups = pair.engine.groups(n, 10)
    changes, _ = s.cursor.markers(raw, bounds, groups, [])
    if not changes:
        return
    paths = b.history(edits, caps, opening)
    frames = pace.EVENTS["0"](raw, paths, bounds, caps)
    row["releases"] += len(frames)
    row["markers"] += len(changes)
    stamps = defaultdict(list)
    for at, g in changes:
        stamps[g].append(at)
    for width in WIDTHS:
        slots = pair.engine.groups(n, width)
        sizes = Counter(slots)
        row["deliveries"][str(width)] += sum(
            sizes[g] for _, _, items in frames for g in {slots[x[0]] for x in items}
        )
    first = s.starts(year, block, w, n)
    for k, r in row["runs"].items():
        second = q.schedule(year, block, w, n, int(k))
        public, pending, writes, fresh = pending_stream(
            frames, first, second, paths, bounds, caps
        )
        full = []
        for i, at, _ in pair.returns(first, second, q.LENGTH):
            if s.recent(stamps[groups[i]], at):
                r["full_fresh"] += 1
                if i in paths:
                    full.append(snapshot(at, i, first, paths, bounds, caps))
        r["writes"] += writes
        r["fresh"] += fresh
        stats = evaluate(public, pending, full, (caps, opening, ends, target))
        for name, value in stats.items():
            r[name] += value


def panel(key):
    fuel, year = key
    spot = fuel == "spot"
    row = blank(1 if spot else q.SIZE + 1)
    if spot:
        support = dict.fromkeys(market.SUPPORT, 0)
        items = list(market.archive(year, support))
    else:
        items = list(p.series(fuel, year))
    for i in range(0, len(items), 100):
        group = items[i : i + 100]
        for w in range(4) if spot else range(4, 24):
            if spot:
                anchors = opening = [2000] * len(group)
                edits = market.changes(group, w, support)
            else:
                start = p.field.base.START + w * p.WEEK
                anchors = [v[0] for _, v in group]
                opening = [v[bisect_right(ts, start) - 1] for ts, v in group]
                edits = p.prior.grid.band.events(group, w)
            week(row, edits, anchors, opening, year, i // 100, w)
    return row


def meta():
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == PLAN_SHA)
    return {
        "plan": PLAN_SHA,
        "sources": [pace.PIN, market.PIN],
        "credit": [pace.CREDIT, market.CREDIT],
        "changes": "Immediate public notifications and expiring local refresh deadlines on historical prices. Synthetic outages, no actual user contacts.",
    }


def validate(doc, fill=False):
    require(
        set(doc) == {*meta(), "panels"} and all(doc[k] == v for k, v in meta().items())
    )
    require(set(doc["panels"]) == set(SETS))
    fuels, spot = pace.read(), market.read()
    for f, periods in SETS.items():
        require(set(doc["panels"][f]) == set(periods))
        for year in periods:
            row = doc["panels"][f][year]
            s.topics.prior.add(blank(1 if f == "spot" else q.SIZE + 1), row)
            if f == "spot":
                source = spot["panels"][f][year]
                controls = {"0": source["gaps"]["360"]["independent"]}
            else:
                source = fuels["panels"][f][year]["0"]
                controls = source["runs"]
                require(
                    row["releases"] == source["publications"]
                    and row["deliveries"]["10"] == source["deliveries"]
                )
            require(
                row["target"] == source["target"]
                and row["markers"] == source["writes"]
                and row["items"] == source["item_weeks"]
            )
            for key in ("hourly", "three", "selective"):
                if fill:
                    row[key] = source[key]
                require(row[key] == source[key])
            require(
                (row["weeks"] + row["items"]) * len(s.topics.HOURLY) == row["hourly"]
            )
            for key, r in row["runs"].items():
                ref = controls[key]
                if fill:
                    r["checks"] = ref["checks"]
                require(
                    r["checks"] == ref["checks"]
                    and r["fresh"] <= r["full_fresh"] == ref["fresh"] <= r["checks"]
                )
                if f != "spot":
                    require(
                        r["full"] == ref["strict"]
                        and r["full_attempts"] == ref["attempts"]
                    )
                require(r["strict"] == r["full"] + r["gained"] - r["lost"])
                require(
                    r["direct"] == r["full"] + r["direct_gained"] - r["direct_lost"]
                )
                require(
                    r["writes"] <= row["deliveries"]["1"] and r["backup"] <= r["strict"]
                )
                for mode, attempts in (
                    ("strict", "attempts"),
                    ("full", "full_attempts"),
                    ("direct", "direct_attempts"),
                ):
                    require(r[mode] <= min(row["target"], r[attempts]))
    return doc


def measure():
    doc = meta() | {"panels": {f: {} for f in SETS}}
    jobs = [(f, y) for f, years in SETS.items() for y in years]
    with ProcessPoolExecutor(8, mp_context=get_context("spawn")) as pool:
        for key, row in zip(jobs, pool.map(panel, jobs), strict=True):
            f, y = key
            doc["panels"][f][y] = row
    return validate(doc, True)


def read():
    data = FILE.read_bytes()
    require(hashlib.sha256(data).hexdigest() == PIN)
    doc = json.loads(data, object_pairs_hook=unique)
    require(pair.base.canonical(doc) == data)
    return validate(doc)


def totals(doc, f, selected=None):
    row = blank(1 if f == "spot" else q.SIZE + 1)
    for y in SETS[f] if selected is None else selected:
        s.topics.prior.add(row, doc["panels"][f][y])
    for run in row["runs"].values():
        base = row["weeks"] + row["items"] + row["releases"]
        for width in WIDTHS:
            run["cost" + str(width)] = (
                base
                + row["deliveries"][str(width)]
                + run["writes"] * 2
                + run["fresh"] * 3
                + run["attempts"]
            )
        run["full_cost"] = (
            base
            + row["deliveries"]["10"]
            + row["markers"]
            + run["checks"]
            + 2 * run["full_fresh"]
            + run["full_attempts"]
        )
        run["direct_cost"] = base + row["deliveries"]["10"] + run["direct_attempts"]
        run["scan"] = run["cost10"] + run["checks"] - run["fresh"]
        run["status"] = run["cost10"] + 28 * row["items"]
    selected_runs = [v for k, v in row["runs"].items() if f == "spot" or k != "0"]
    row["summary"] = q.summarize(selected_runs)
    row["pass"] = {
        factor: {
            w: sum(
                0 < 95 * row["target"] <= 100 * r["strict"]
                and factor * r["cost" + str(w)] <= row["hourly"]
                for r in selected_runs
            )
            for w in WIDTHS
        }
        for factor in (10, 100)
    }
    return row


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    action = cli.add_mutually_exclusive_group()
    action.add_argument("--measure", action="store_true")
    action.add_argument("--replay", action="store_true")
    args = cli.parse_args()
    if args.measure:
        doc = measure()
        with FILE.open("xb") as f:
            f.write(pair.base.canonical(doc))
        print(hashlib.sha256(FILE.read_bytes()).hexdigest())
    else:
        doc = read()
        if args.replay:
            require(doc == measure())
    for name in SETS:
        row = totals(doc, name)
        print(name, row["target"], row["summary"]["strict"], row["pass"])
