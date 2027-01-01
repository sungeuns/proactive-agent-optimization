"""Five independent private limits over one merchant's public price journal."""

import argparse
import hashlib
import json
from bisect import bisect_left
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context

from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_window_wait as prior

grid, base, ref, p = prior.grid, prior.base, prior.ref, prior.prior
MAIN, EXTRA, YEARS, WEEK = prior.MAIN, prior.EXTRA, prior.YEARS, prior.WEEK
STEM = ref.field.STEM + "-window-group"
PLAN = ref.source.ROOT / "research" / f"{STEM}-plan.ko.md"
FILE = ref.source.ROOT / "results/measured" / f"{STEM}.json"
PLAN_SHA = "ed78fb4c730ce06a242e41666745fce0a8cd0a7a9264408e7a9fc9f92bd3b933"
PIN = "8a9c8f71de37ed74221d344572804ad68465868e6ac78ee9fcecea289308b602"
CREDIT = prior.CREDIT | {
    "changes": "Simulated independent private thresholds over one journal of French fuel price observations. No real users, notifications or deliveries."
}
LIMITS = (18, 19, 20, 21, 22)
N = len(LIMITS)
SCOPES = ("all", "sparse")
COUNTS = ("weeks", "item_weeks", "sent", "items", "shared_rechecks")
FIELDS = (
    "watched",
    "episodes",
    "target",
    "three_target",
    "watched_deliveries",
    "useful_deliveries",
    "useful",
    "requests",
    "skipped",
    "local",
    "fresh",
    "timely",
    "paired",
    "strict",
    "three_strict",
)
COMPARISONS = {
    "shared": "",
    "shared_origin": "",
    "devices": "_naive",
    "dedup": "_naive",
    "full": "_delivered",
    "full_origin": "_delivered",
}


def blank():
    return dict.fromkeys(COUNTS, 0) | {
        "agents": {str(d): dict.fromkeys(FIELDS, 0) for d in LIMITS}
    }


def publish(public, paths):
    """Shared seller work only. The journal carries intervening increases."""
    frames = []
    for t, i, _, _ in public:
        if t + 5 > WEEK:
            break
        if not frames or t + 5 > frames[-1][0]:
            frames.append((min(t + 2705, WEEK), {}))
        frames[-1][1].setdefault(i, t)
    return [
        (
            at * 1000,
            {i: (start, p.quote(paths[i], at * 1000)) for i, start in items.items()},
        )
        for at, items in frames
    ]


def receive(frames, paths, caps):
    """Use the last still-active private crossing after the first public drop."""
    packets = []
    for stamp, items in frames:
        matched = {}
        for i, (start, (price, deadline)) in items.items():
            if price > caps[i]:
                continue
            ts, vs = paths[i]
            first = bisect_left(ts, start)
            stop = bisect_left(ts, stamp // 1000 - 4)
            for j in range(stop - 1, first - 1, -1):
                if vs[j] > caps[i] >= vs[j + 1]:
                    matched[(i, ts[j])] = deadline
                    break
        packets.append((stamp, items, matched))
    return packets


def assess(paths, ends, packets, watch):
    """Rechecks are decisions per device. Sharing is applied afterwards."""
    row = dict.fromkeys(FIELDS, 0)
    row["watched"] = len(watch)
    spans = {k: e for k, e in ends.items() if k[0] in watch}
    row["episodes"] = len(spans)
    hits = {}
    for name, visits in p.core.fit.GRIDS.items():
        hits[name] = {
            key
            for key, e in spans.items()
            if p.core.fit.outcome(key[1], e, visits) == "within3h"
        }
    row["target"] = len(hits["hourly"])
    row["three_target"] = len(hits["three"])
    done = set()
    checks = set()
    for published, items, matched in packets:
        row["watched_deliveries"] += any(i in watch for i in items)
        row["useful"] += sum(k in spans for k in matched)
        at = published + 500
        if at >= p.END:
            continue
        pending = {k: end for k, end in matched.items() if k in spans and k not in done}
        if not pending:
            continue
        row["useful_deliveries"] += 1
        source = "local"
        if any(until <= at + 4130 for until in pending.values()):
            if len(checks) < 56:
                checks.add(at)
                pending = {
                    k: p.quote(paths[k[0]], at)[1]
                    for k, e in spans.items()
                    if k not in done and (k[1] + 5) * 1000 <= at < (e + 5) * 1000
                }
                source = "fresh"
            else:
                row["skipped"] += 1
        for key, until in pending.items():
            done.add(key)
            if at + 4130 >= until:
                continue
            _, s = key
            e = spans[key]
            require((s + 5) * 1000 <= at < (e + 5) * 1000)
            row[source] += 1
            if at + 500 > (s + 10805) * 1000:
                continue
            row["timely"] += 1
            row["paired"] += key in hits["hourly"]
            if at + 500 < e * 1000 and at + 500 <= (s + 10800) * 1000:
                row["strict"] += key in hits["hourly"]
                row["three_strict"] += key in hits["three"]
    row["requests"] = 1 + len(checks)
    return row, checks


def week(rows, edits, anchors):
    bounds = [(a - 22, a - 18) for a in anchors]
    paths, mid, _, _ = grid.inputs(edits, bounds, [a - 20 for a in anchors])
    frames = publish(p.core.publish(edits, bounds), paths)
    costs = {k: set() for k in SCOPES}
    all_items = set(range(len(anchors)))
    for j, d in enumerate(LIMITS):
        caps = [a - d for a in anchors]
        spans = mid if d == 20 else grid.lag.timeline(edits, caps)[1]
        ends = {(i, s): end for i, s, end in spans}
        packets = receive(frames, paths, caps)
        for scope, watch in (
            ("all", all_items),
            ("sparse", set(range(j, len(anchors), N))),
        ):
            counts, checks = assess(paths, ends, packets, watch)
            prior.add(rows[scope]["agents"][str(d)], counts)
            costs[scope].update(checks)
    for scope, row in rows.items():
        row["weeks"] += 1
        row["item_weeks"] += len(anchors)
        row["sent"] += len(frames)
        row["items"] += sum(len(items) for _, items in frames)
        row["shared_rechecks"] += len(costs[scope])


def panel(year):
    support = dict.fromkeys(ref.field.SUPPORT, 0)
    items = [
        (ts, grid.band.rhythm.holdout.normalize(raw) if int(year) <= 2021 else raw)
        for ts, raw in ref.field.histories(year, YEARS[year], support)
    ]
    require(len(items) == support["selected"])
    rows = {scope: blank() for scope in SCOPES}
    for i in range(0, len(items), 100):
        group = items[i : i + 100]
        anchors = [values[0] for _, values in group]
        for w in range(4, 24):
            week(rows, grid.band.events(group, w), anchors)
    return rows


def summarize(row):
    for field in FIELDS:
        row[field] = sum(agent[field] for agent in row["agents"].values())
    w, s, u = row["weeks"], row["sent"], row["shared_rechecks"]
    row["closes"] = w
    row["deliveries"] = N * s
    row["rechecks"] = row["requests"] - N * w
    shared = s + w + u
    full = shared + N * s + row["requests"]
    cost = row["costs"] = {
        "shared": shared,
        "shared_origin": shared + s,
        "devices": s + N * s + row["requests"],
        "dedup": shared + N * s,
        "full": full,
        "full_origin": full + s,
    }
    row["ceiling"] = {}
    row["gates"] = {name: {} for name in COMPARISONS}
    for base_name, target, paired in (
        ("hourly", "target", "strict"),
        ("three", "three_target", "three_strict"),
    ):
        h = w * len(p.core.fit.GRIDS[base_name])
        cost[base_name] = h
        cost[base_name + "_naive"] = N * h
        cost[base_name + "_delivered"] = (N + 1) * h
        row["ceiling"][base_name] = h // (s + w) if s + w else None
        for part in (*row["agents"].values(), row):
            part[base_name + "_95"] = (
                part[target] > 0 and 100 * part[paired] >= 95 * part[target]
            )
        for name, suffix in COMPARISONS.items():
            for scale in (10, 100):
                row["gates"][name][f"{base_name}_{scale}x"] = (
                    row[base_name + "_95"]
                    and cost[name] * scale <= cost[base_name + suffix]
                )
    return row


def totals(doc, size=100, selected=MAIN, scope="all"):
    require(size == 100 and scope in SCOPES)
    result = blank()
    for y in selected:
        prior.add(result, doc["panels"][y][scope])
    return summarize(result)


def check(doc):
    require(set(doc) == {"plan", "credit", "reference", "panels"})
    require(doc["plan"] == PLAN_SHA == hashlib.sha256(PLAN.read_bytes()).hexdigest())
    require(
        doc["credit"] == CREDIT
        and doc["reference"] == prior.PIN
        and doc["panels"].keys() == YEARS.keys()
    )
    old = prior.read()
    for year, scopes in doc["panels"].items():
        require(set(scopes) == set(SCOPES))
        control = old["panels"][year]["100"]
        expected = control["waits"]["45"]
        for scope, row in scopes.items():
            prior.add(blank(), row)
            w, s = row["weeks"], row["sent"]
            require(
                w == control["weeks"]
                and s == expected["sent"]
                and row["items"] == expected["items"]
            )
            require(row["item_weeks"] == scopes["all"]["item_weeks"])
            if scope == "all":
                twenty = row["agents"]["20"]
                require(all(twenty[k] == control[k] for k in ("episodes", "target")))
                require(
                    all(
                        twenty[k] == expected[k]
                        for k in (
                            "requests",
                            "skipped",
                            "local",
                            "fresh",
                            "timely",
                            "paired",
                            "strict",
                            "useful",
                        )
                    )
                )
            for agent in row["agents"].values():
                require(w <= agent["requests"] <= 57 * w)
                require(
                    agent["requests"] - w + agent["skipped"]
                    <= agent["useful_deliveries"]
                    <= agent["watched_deliveries"]
                    <= s
                )
                require(
                    agent["useful_deliveries"] <= agent["useful"] <= agent["episodes"]
                )
                require(
                    agent["strict"]
                    <= agent["paired"]
                    <= agent["target"]
                    <= agent["episodes"]
                )
                require(
                    agent["three_strict"] <= agent["three_target"] <= agent["episodes"]
                )
                require(
                    max(agent["paired"], agent["three_strict"])
                    <= agent["timely"]
                    <= agent["local"] + agent["fresh"]
                    <= agent["episodes"]
                )
                require(agent["requests"] - w <= row["shared_rechecks"])
                if scope == "all":
                    require(agent["watched_deliveries"] == s)
            require(
                row["shared_rechecks"]
                <= sum(a["requests"] - w for a in row["agents"].values())
            )
            require(
                sum(a["watched"] for a in row["agents"].values())
                == row["item_weeks"] * (N if scope == "all" else 1)
            )
    return doc


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    require(hashlib.sha256(raw).hexdigest() == PIN and base.canonical(doc) == raw)
    return check(doc)


def measure():
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == PLAN_SHA)
    with ProcessPoolExecutor(3, mp_context=get_context("spawn")) as pool:
        panels = dict(zip(YEARS, pool.map(panel, YEARS), strict=True))
    return check(
        {"plan": PLAN_SHA, "credit": CREDIT, "reference": prior.PIN, "panels": panels}
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--measure", action="store_true")
    group.add_argument("--replay", action="store_true")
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
    for scope in SCOPES:
        r = totals(doc, scope=scope)
        print(scope, r["strict"], r["target"], r["costs"])
