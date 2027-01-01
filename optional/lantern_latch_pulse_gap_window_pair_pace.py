"""Change only public batching latency. No device contacts or live sales."""

import argparse
import hashlib
import json
from bisect import bisect_right
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from types import FunctionType, SimpleNamespace

from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_window_pair_seeds as q

s, p, b, base, pair = q.s, q.p, q.b, q.base, q.pair
YEARS, FUELS, MAIN, EXTRA = q.YEARS, q.FUELS, q.MAIN, q.EXTRA
STEM = pair.STEM + "-pace"
FILE = pair.FILE.with_name(f"{STEM}.json")
PLAN = pair.PLAN.with_name(f"{STEM}-plan.ko.md")
PLAN_SHA = "1f65fc9d3b6ee05de6a54c51861b9ec40dfa1a395b48cff534c7beda5616cdec"
PIN = "68f868a5a2010875d36667c565c0c043de3a4a7c59a22fd8633e36d3b7092f67"
CREDIT = q.CREDIT | {
    "changes": "Offline seller timing sensitivity over French diesel and SP95. No user contact or real notification."
}
WAITS = (0, 5, 15, 45)
EXTRA_FIELDS = ("gained", "lost", "price_gained", "price_lost")
FIXED = ("checks", "overlap_ms", "oracle")


def events_at(minutes):
    """Reuse the public schedule code with a private wait constant, never mutate it."""
    require(minutes in WAITS)
    e = pair.engine
    pub = FunctionType(
        e.publications.__code__,
        dict(vars(e), WAIT=minutes * 60000),
        argdefs=e.publications.__defaults__,
    )
    local = SimpleNamespace(LAG=e.LAG, groups=e.groups, publications=pub, match=e.match)
    return FunctionType(b.events.__code__, dict(vars(b), engine=local))


EVENTS = {str(w): events_at(w) for w in WAITS}


def blank():
    rows = {}
    for key in EVENTS:
        row = rows[key] = q.blank() | {"publications": 0, "deliveries": 0}
        for r in row["runs"].values():
            r.update(dict.fromkeys(EXTRA_FIELDS, 0))
    return rows


def prepare(frames, members, groups, first):
    ready, retry = [], []
    checks = 0
    for at, fee, items in frames:
        indexed = {item[0]: item for item in items}
        recipients = [i for g in {groups[i] for i in indexed} for i in members[g]]
        require(len(recipients) == fee)
        checks += fee
        for i in recipients:
            if s.down(at, i, first, q.LENGTH):
                retry.append((at, i, indexed.get(i)))
            elif i in indexed:
                ready.append((at, 1, *indexed[i], False))
    return ready, retry, checks


def week(rows, edits, anchors, opening, year, block, w):
    n = len(anchors)
    bounds = [(x - 22, x - 18) for x in anchors]
    caps = [x - 20 for x in anchors]
    ends, target = p.ledger(edits, caps, opening)
    args = caps, opening, ends, target
    raw = [(t * 1000, i, x, y) for t, i, x, y in edits]
    groups = pair.engine.groups(n, 10)
    changes, _ = s.cursor.markers(raw, bounds, groups, [])
    for row in rows.values():
        row["target"] += len(target)
        row["item_weeks"] += n
        row["base"] += n + 1
        row["writes"] += len(changes)
    # All seven daily checks, including silent weeks, are accounted for via
    # prior pinned geometry. No effective drop means no member can be marked.
    if not changes:
        return
    first = s.starts(year, block, w, n)
    paths = b.history(edits, caps, opening)
    members = defaultdict(list)
    for i, scope in enumerate(groups):
        members[scope].append(i)
    markers = defaultdict(list)
    for t, g in changes:
        markers[g].append(t)
    latest = [markers[g] for g in groups]
    schedules = {}
    for key, make in EVENTS.items():
        frames = make(raw, paths, bounds, caps)
        row = rows[key]
        ready, retry, fee = prepare(frames, members, groups, first)
        row["base"] += len(frames) + fee
        row["deliveries"] += fee
        row["publications"] += len(frames)
        schedules[key] = ready, retry, fee + len(retry)
    for k in range(q.SIZE + 1):
        second = q.schedule(year, block, w, n, k)
        recoveries = []
        fresh = lookups = 0
        for i, at, _ in pair.returns(first, second, q.LENGTH):
            if latest[i] and s.recent(latest[i], at):
                fresh += 1
                backup = s.down(at, i, first, q.LENGTH)
                lookups += 1 + backup
                if i in paths:
                    recoveries.append(
                        (
                            at,
                            0,
                            *b.recovery(at, i, paths[i], bounds[i], caps[i]),
                            backup,
                        )
                    )
        matches = {}
        for key, (ready, retry, checks) in schedules.items():
            dest = rows[key]["runs"][str(k)]
            stream = ready + recoveries
            dropped = 0
            for at, i, item in retry:
                if s.down(at, i, second, q.LENGTH):
                    dropped += 1
                elif item is not None:
                    stream.append((at, 1, *item, True))
            stream.sort(key=lambda x: x[:2])
            stats, hits = pair.score(stream, *args)
            price, other = pair.score(stream, *args, price=True)
            matches[key] = hits, other
            for name in ("strict", "primary", "backup", "attempts"):
                dest[name] += stats[name]
            dest["price"] += len(other)
            dest["price_attempts"] += price["attempts"]
            dest["fresh"] += fresh
            dest["screen_checks"] += checks + lookups
            dest["dropped"] += dropped
        control, price_control = matches["45"]
        for key, (hits, other) in matches.items():
            dest = rows[key]["runs"][str(k)]
            dest["gained"] += len(hits - control)
            dest["lost"] += len(control - hits)
            dest["price_gained"] += len(other - price_control)
            dest["price_lost"] += len(price_control - other)


def panel(args):
    fuel, year = args
    stations = list(p.series(fuel, year))
    rows = blank()
    for i in range(0, len(stations), 100):
        group = stations[i : i + 100]
        anchors = [v[0] for _, v in group]
        for w in range(4, 24):
            start = p.field.base.START + w * p.WEEK
            opening = [v[bisect_right(ts, start) - 1] for ts, v in group]
            week(
                rows,
                p.prior.grid.band.events(group, w),
                anchors,
                opening,
                year,
                i // 100,
                w,
            )
    return rows


def project(row):
    return {name: row[name] for name in q.FIXED} | {
        "runs": {k: {name: r[name] for name in q.NAMES} for k, r in row["runs"].items()}
    }


def totals(doc, fuel="diesel", selected=YEARS):
    panels = doc["panels"][fuel]
    waits = {}
    for key in EVENTS:
        rows = {y: panels[y][key] for y in selected}
        subset = {"panels": {fuel: {y: project(r) for y, r in rows.items()}}}
        out = waits[key] = q.totals(subset, fuel, rows)
        for name in ("publications", "deliveries"):
            out[name] = sum(r[name] for r in rows.values())
        for k, r in enumerate([out["reference"], *out["seeds"]]):
            for name in EXTRA_FIELDS:
                r[name] = sum(z["runs"][str(k)][name] for z in rows.values())
        out["summary"] = q.summarize(out["seeds"])
    return {
        name: waits["45"][name]
        for name in ("target", "hourly", "three", "selective", "count")
    } | {"waits": waits}


def check(doc):
    require(set(doc) == {"reference", "plan", "panels", "credit"})
    require(doc["plan"] == PLAN_SHA == hashlib.sha256(PLAN.read_bytes()).hexdigest())
    require(doc["reference"] == q.PIN and doc["credit"] == CREDIT)
    require(set(doc["panels"]) == set(FUELS))
    old = q.read()
    for fuel, years in doc["panels"].items():
        require(years.keys() == YEARS.keys())
        for year, waits in years.items():
            s.topics.prior.add(blank(), waits)
            source = old["panels"][fuel][year]
            require(project(waits["45"]) == source)
            for key, row in waits.items():
                require(
                    all(row[name] == source[name] for name in q.FIXED if name != "base")
                )
                require(
                    row["base"] - row["deliveries"] - row["publications"]
                    == source["base"]
                    - waits["45"]["deliveries"]
                    - waits["45"]["publications"]
                )
                for k, r in row["runs"].items():
                    control = source["runs"][k]
                    require(all(r[name] == control[name] for name in (*FIXED, "fresh")))
                    require(r["strict"] == r["primary"] + r["backup"] <= r["attempts"])
                    require(max(r["strict"], r["price"]) <= r["oracle"])
                    require(
                        r["price"] <= r["price_attempts"]
                        and r["dropped"] <= row["deliveries"]
                    )
                    for name, prefix in (("strict", ""), ("price", "price_")):
                        require(
                            r[name]
                            == control[name] + r[prefix + "gained"] - r[prefix + "lost"]
                        )
                    if key == "45":
                        require(all(r[f] == 0 for f in EXTRA_FIELDS))
    return doc


def read():
    raw = FILE.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == PIN)
    doc = json.loads(raw, object_pairs_hook=unique)
    require(base.canonical(doc) == raw)
    return check(doc)


def measure():
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == PLAN_SHA)
    old = q.read()
    jobs = [(f, y) for f in FUELS for y in YEARS]
    panels = {f: {} for f in FUELS}
    with ProcessPoolExecutor(8, mp_context=get_context("spawn")) as pool:
        for (f, y), rows in zip(jobs, pool.map(panel, jobs), strict=True):
            source = old["panels"][f][y]
            for row in rows.values():
                for name in ("hourly", "three", "selective"):
                    row[name] = source[name]
                for k, r in row["runs"].items():
                    for name in FIXED:
                        r[name] = source["runs"][k][name]
            panels[f][y] = rows
    return check(
        {"plan": PLAN_SHA, "reference": q.PIN, "credit": CREDIT, "panels": panels}
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    opts = parser.add_mutually_exclusive_group()
    opts.add_argument("--measure", action="store_true")
    opts.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.measure:
        doc = measure()
        with FILE.open("xb") as f:
            f.write(base.canonical(doc))
        print(hashlib.sha256(FILE.read_bytes()).hexdigest())
    else:
        doc = read()
        if args.replay:
            require(measure() == doc)
    for fuel in FUELS:
        for key, r in totals(doc, fuel)["waits"].items():
            print(fuel, key, r["pass95"], r["summary"]["strict"])
