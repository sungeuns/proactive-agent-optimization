"""Paired screen replay using fixed hourly group selection or immediate drops."""

import argparse
import hashlib
import json
from bisect import bisect_left, bisect_right
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context

from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_window_pair_pace as pace

s, p, b, base, pair, q = pace.s, pace.p, pace.b, pace.base, pace.pair, pace.q
YEARS, FUELS = q.YEARS, q.FUELS
STEM = pair.STEM + "-hourly"
FILE = pair.FILE.with_name(f"{STEM}.json")
PLAN = pair.PLAN.with_name(f"{STEM}-plan.ko.md")
PLAN_SHA = "6b0baba85b545a41e76b87807676e903616cc0143b2d7e60976c64fc14b70392"
PIN = "0e27e112e2a8579cc31dc1552a8e651372583c24aa9d4d1e72019f1e7d6ab791"
CREDIT = q.CREDIT | {
    "changes": "Selective hourly vs immediate updates across paired screens on historical French fuel prices. No user contact or real notification."
}
CLOCKS = ("immediate", "hourly")
ARMS = ("immediate", "hourly", "immediate_return", "hourly_return")
GRID = tuple(t * 1000 for t in s.topics.HOURLY)


def blank():
    rows = {key: q.blank() | {"publications": 0, "deliveries": 0} for key in ARMS}
    for row in rows.values():
        for run in row["runs"].values():
            run.update(dict.fromkeys(pace.EXTRA_FIELDS, 0))
    return rows


def buckets(changes):
    """Each change is an already-effective (ms, group) marker. The final close is universal."""
    selected = defaultdict(set)
    for at, scope in changes:
        slot = bisect_left(GRID, at)
        if slot < len(GRID) - 1:
            selected[GRID[slot]].add(scope)
    return selected


def hourly(changes, members, paths, bounds, caps):
    # A quiet item has its unchanged opening price. Include it in the fee, but
    # it cannot trigger a decision and need not occupy a scoring tuple.
    for at, scopes in sorted(buckets(changes).items()):
        recipients = [i for g in sorted(scopes) for i in members[g]]
        data = [
            b.recovery(at, i, paths[i], bounds[i], caps[i])
            for i in recipients
            if i in paths
        ]
        yield at, len(recipients), data


def week(rows, edits, anchors, opening, year, block, w):
    """Accumulate one seven-day replay. Publications and deliveries include closes."""
    n = len(anchors)
    bounds = [(x - 22, x - 18) for x in anchors]
    caps = [x - 20 for x in anchors]
    ends, target = p.ledger(edits, caps, opening)
    raw = [(t * 1000, i, x, y) for t, i, x, y in edits]
    groups = pair.engine.groups(n, 10)
    members = defaultdict(list)
    for i, scope in enumerate(groups):
        members[scope].append(i)
    changes, _ = s.cursor.markers(raw, bounds, groups, [])
    # Reconstruct the unlagged cost-only baseline separately. It is never
    # used by either policy to decide what to publish or when to show it.
    submitted = [
        (t * 1000, groups[i])
        for t, i, _, _ in p.prior.prior.core.publish(edits, bounds)
    ]
    original = (
        len(GRID)
        + n
        + sum(len(members[g]) for scopes in buckets(submitted).values() for g in scopes)
    )
    for arm, row in rows.items():
        row["target"] += len(target)
        row["item_weeks"] += n
        row["base"] += n + (len(GRID) if arm.startswith("hourly") else 1)
        row["publications"] += len(GRID) if arm.startswith("hourly") else 1
        row["deliveries"] += n
        row["selective"] += original
        row["hourly"] += (n + 1) * len(GRID)
        row["three"] += (n + 1) * len(s.topics.THREE)
        if arm.endswith("_return"):
            row["writes"] += len(changes)
    # An empty week still contributes each shared hourly read and the full
    # close. Geometry, including checks in empty weeks, comes from pace below.
    if not changes:
        return
    first = s.starts(year, block, w, n)
    paths = b.history(edits, caps, opening)
    markers = defaultdict(list)
    for t, g in changes:
        markers[g].append(t)
    latest = [markers[g] for g in groups]
    schedules = {}
    for key, frames in zip(
        CLOCKS,
        (
            pace.EVENTS["0"](raw, paths, bounds, caps),
            list(hourly(changes, members, paths, bounds, caps)),
        ),
        strict=True,
    ):
        ready, retry, fee = pace.prepare(frames, members, groups, first)
        schedules[key] = ready, retry, fee + len(retry)
        for arm in (key, key + "_return"):
            row = rows[arm]
            extra = len(frames) if key == "immediate" else 0
            row["base"] += extra + fee
            row["publications"] += extra
            row["deliveries"] += fee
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
            available = ready.copy()
            dropped = 0
            for at, i, item in retry:
                if s.down(at, i, second, q.LENGTH):
                    dropped += 1
                elif item is not None:
                    available.append((at, 1, *item, True))
            for back in (False, True):
                arm = key + "_return" if back else key
                dest = rows[arm]["runs"][str(k)]
                stream = available + recoveries if back else available
                stream.sort(key=lambda z: z[:2])
                stats, hits = pair.score(stream, caps, opening, ends, target)
                price, other = pair.score(
                    stream, caps, opening, ends, target, price=True
                )
                matches[arm] = hits, other
                for name in ("strict", "primary", "backup", "attempts"):
                    dest[name] += stats[name]
                dest["price"] += len(other)
                dest["price_attempts"] += price["attempts"]
                dest["fresh"] += fresh if back else 0
                dest["screen_checks"] += checks + (lookups if back else 0)
                dest["dropped"] += dropped
                control, price_control = matches[
                    "immediate_return" if back else "immediate"
                ]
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


def totals(doc, fuel="diesel", selected=YEARS):
    """Report the original schedule separately from the 32 timing variations."""
    panels = doc["panels"][fuel]
    out = {}
    for arm in ARMS:
        rows = {y: panels[y][arm] for y in selected}
        out[arm] = r = q.totals(
            {"panels": {fuel: {y: pace.project(row) for y, row in rows.items()}}},
            fuel,
            rows,
        )
        for name in ("publications", "deliveries"):
            r[name] = sum(row[name] for row in rows.values())
        for k, run in enumerate([r["reference"], *r["seeds"]]):
            for name in pace.EXTRA_FIELDS:
                run[name] = sum(row["runs"][str(k)][name] for row in rows.values())
        r["summary"] = q.summarize(r["seeds"])
    return out


def check(doc):
    require(set(doc) == {"reference", "plan", "credit", "panels"})
    require(doc["plan"] == PLAN_SHA == hashlib.sha256(PLAN.read_bytes()).hexdigest())
    require(doc["reference"] == pace.PIN and doc["credit"] == CREDIT)
    require(set(doc["panels"]) == set(FUELS))
    old = pace.read()
    for fuel, years in doc["panels"].items():
        require(years.keys() == YEARS.keys())
        for y, rows in years.items():
            s.topics.prior.add(blank(), rows)
            source = old["panels"][fuel][y]["0"]
            require(pace.project(rows["immediate_return"]) == pace.project(source))
            for arm, row in rows.items():
                require(
                    all(
                        row[name] == source[name]
                        for name in q.FIXED
                        if name not in ("base", "writes")
                    )
                )
                require(row["base"] == row["publications"] + row["deliveries"])
                back = arm.endswith("_return")
                require(row["writes"] == (source["writes"] if back else 0))
                baseline = rows["immediate_return" if back else "immediate"]
                for k, run in row["runs"].items():
                    original = source["runs"][k]
                    require(
                        run["strict"]
                        == run["primary"] + run["backup"]
                        <= run["attempts"]
                    )
                    require(run["price"] <= run["price_attempts"])
                    require(
                        max(run["price"], run["strict"])
                        <= run["oracle"]
                        == original["oracle"]
                    )
                    for name in ("fresh", "checks"):
                        require(run[name] == (original[name] if back else 0))
                    for name, prefix in (("strict", ""), ("price", "price_")):
                        control = baseline["runs"][k][name]
                        require(
                            run[name]
                            == control + run[prefix + "gained"] - run[prefix + "lost"]
                        )
                        require(
                            run[prefix + "lost"] <= control
                            and run[prefix + "gained"] + control <= row["target"]
                        )
    return doc


def read():
    raw = FILE.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == PIN)
    doc = json.loads(raw, object_pairs_hook=unique)
    require(base.canonical(doc) == raw)
    return check(doc)


def measure():
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == PLAN_SHA)
    old = pace.read()
    jobs = [(f, y) for f in FUELS for y in YEARS]
    panels = {f: {} for f in FUELS}
    with ProcessPoolExecutor(8, mp_context=get_context("spawn")) as pool:
        for (f, y), rows in zip(jobs, pool.map(panel, jobs), strict=True):
            source = old["panels"][f][y]["0"]
            for arm, row in rows.items():
                for k, r in row["runs"].items():
                    for name in pace.FIXED:
                        if name != "checks" or arm.endswith("_return"):
                            r[name] = source["runs"][k][name]
            panels[f][y] = rows
    return check(
        {"plan": PLAN_SHA, "reference": pace.PIN, "credit": CREDIT, "panels": panels}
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
        for arm, r in totals(doc, fuel).items():
            print(fuel, arm, r["pass95"], r["summary"]["strict"], r["summary"]["coord"])
