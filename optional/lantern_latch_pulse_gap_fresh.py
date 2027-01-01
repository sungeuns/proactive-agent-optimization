"""Do public prices survive a delayed handoff? Local historical replay only.

A public frame carries a publication-time price and the latest crossing of
each of five reference levels in this batch. Only the receiving device uses
the private level. The shadow comparison is not a permission to notify.
"""

import argparse
import hashlib
import json
from bisect import bisect_right
from concurrent.futures import ProcessPoolExecutor
from itertools import pairwise
from multiprocessing import get_context

from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_density as density

ref, base, rhythm = density.ref, density.base, density.rhythm
MAIN, EXTRA, YEARS = density.MAIN, density.EXTRA, density.YEARS
WEEK = density.WEEK
STEM = ref.field.STEM + "-fresh"
PLAN = ref.source.ROOT / "research" / f"{STEM}-plan.ko.md"
FILE = ref.source.ROOT / "results/measured" / f"{STEM}.json"
PLAN_SHA = "2eb25940e3b9548c8065aae2cf708f026e42c32646c135b724d82813c2dd7434"
PIN = "bc53a53c04dc60d94667a170a793a8a44a7641cbab46a48a266eaf714c363b5b"
CREDIT = density.CREDIT | {
    "changes": "French diesel notices as simulated totals. Public reference-band crossings, publication snapshots and delayed reception. No actual offers or alerts."
}
SIZES = (100, 500)
WINDOWS = (0, 170)
DELAYS = (0, 10, 60)
LEVELS = (18, 19, 20, 21, 22)
ROW = 2 + 5 + 4 * len(LEVELS)
ARMS = ("shadow", "exact", "recheck")
COUNTS = (
    "weeks",
    "all_frames",
    "band_changes",
    "episodes",
    "ended",
    "close",
    "hourly_within3h",
)
FIELDS = (
    "sent",
    "rows",
    "late_bundles",
    "published",
    "candidates",
    "read_bundles",
    "same",
    "restarted",
    "expired",
    "same_changed",
    "restarted_same",
    "elapsed3h",
    "same3h",
    "exact3h",
)
SCORES = ("found", "within3h", "both_within3h")


def key(window, delay):
    return f"w{window}_d{delay}"


def blank():
    return {
        "counts": dict.fromkeys(COUNTS, 0),
        "modes": {
            key(w, d): dict.fromkeys(FIELDS, 0)
            | {"arms": {a: dict.fromkeys(SCORES, 0) for a in ARMS}}
            for w in WINDOWS
            for d in DELAYS
        },
    }


def price(path, at):
    times, values = path
    return values[bisect_right(times, at) - 1]


def week_data(stations, week):
    """Use the seller's order, original weekly boundaries and April 7 references."""
    paths, events, caps, episodes = [], [], [], {}
    drops = 0
    for i, (times, prices) in enumerate(stations):
        path = rhythm.poll.years.events.week(times, prices, base.START + week * WEEK)
        paths.append(tuple(zip(*path, strict=True)))
        initial = prices[0]
        caps.append(initial - 20)
        for start, end in rhythm.poll.early.intervals(path, caps[i]):
            episodes[i, start] = end
        for (_, old), (t, new) in pairwise(path):
            if old <= new:
                continue
            drops += 1
            if old > initial - 22 and new <= initial - 18:
                levels = tuple(
                    j for j, d in enumerate(LEVELS) if old > initial - d >= new
                )
                require(levels)
                events.append((t, i, levels))
    require(
        {(i, t) for t, i, levels in events if LEVELS.index(20) in levels}
        == set(episodes)
    )
    return paths, sorted(events), caps, episodes, drops


def publish(paths, events, window):
    """Keep one last crossing time per public level, including expired items."""

    def body(at, items):
        raw = bytearray()
        for i, starts in sorted(items.items()):
            raw.extend(i.to_bytes(2))
            raw.extend(price(paths[i], at).to_bytes(5))
            for t in starts:
                raw.extend(t.to_bytes(4))
        return bytes(raw)

    pending = {}
    deadline = 0
    for t, i, levels in events:
        if pending and t > deadline:
            yield deadline, body(deadline, pending)
            pending = {}
        if not pending:
            deadline = min(t + 60 * window, WEEK)
        starts = pending.setdefault(i, [0] * len(LEVELS))
        for j in levels:
            starts[j] = t
    if pending:
        yield deadline, body(deadline, pending)


def candidates(body, caps, at):
    """Receiver selects the center threshold with no future observations."""
    require(body and len(body) % ROW == 0)
    previous = -1
    for pos in range(0, len(body), ROW):
        row = body[pos : pos + ROW]
        i = int.from_bytes(row[:2])
        amount = int.from_bytes(row[2:7])
        times = [int.from_bytes(row[j : j + 4]) for j in range(7, ROW, 4)]
        require(previous < i < len(caps) and amount > 0 and 0 < max(times) <= at)
        previous = i
        start = times[LEVELS.index(20)]
        if start and amount <= caps[i]:
            yield i, start, amount


def charge(arm, found, quick, hourly):
    arm["found"] += found
    arm["within3h"] += len(quick)
    arm["both_within3h"] += len(quick & hourly)


def simulate(row, bundles, delay, paths, caps, ends, hourly):
    """Grade the same episode identity, and separately the exact indicated price."""
    close = {e: WEEK for e, end in ends.items() if end > WEEK}
    shadow, exact = close.copy(), close.copy()
    visits = []
    for at, n, eligible in bundles:
        row["sent"] += 1
        row["rows"] += n
        row["published"] += len(eligible)
        tick = at + delay * 60
        if tick >= WEEK:
            row["late_bundles"] += 1
            continue
        if eligible:
            visits.append(tick)
        for i, start, amount in eligible:
            event = (i, start)
            require(start <= at < ends[event])
            quick = tick - start <= 10800
            row["candidates"] += 1
            row["elapsed3h"] += quick
            now = price(paths[i], tick)
            if tick < ends[event]:
                require(now <= caps[i])
                row["same"] += 1
                row["same3h"] += quick
                shadow[event] = tick
                if now == amount:
                    exact[event] = tick
                    row["exact3h"] += quick
                else:
                    row["same_changed"] += 1
            elif now <= caps[i]:
                row["restarted"] += 1
                row["restarted_same"] += now == amount
            else:
                row["expired"] += 1
    row["read_bundles"] += len(visits)
    for name, observed in (("shadow", shadow), ("exact", exact)):
        timely = {e for e, t in observed.items() if t - e[1] <= 10800}
        charge(row["arms"][name], len(observed), timely, hourly)
    # A read reveals all live new entries at its time, even on other items.
    visits.append(WEEK)
    found, indices = ref.seen([(s, e) for (_, s), e in ends.items()], visits)
    events = list(ends)
    timely = {events[i] for i in indices}
    charge(row["arms"]["recheck"], found, timely, hourly)


def score_week(parts, stations, week):
    paths, events, caps, ends, drops = week_data(stations, week)
    p = parts["active" if events else "quiet"]
    c = p["counts"]
    c["weeks"] += 1
    c["all_frames"] += drops
    c["band_changes"] += len(events)
    c["episodes"] += len(ends)
    closed = sum(end <= WEEK for end in ends.values())
    c["ended"] += closed
    c["close"] += len(ends) - closed
    hourly = {e for e, end in ends.items() if next_hour(e[1]) < end}
    c["hourly_within3h"] += len(hourly)
    if not events:
        return
    for w in WINDOWS:
        bundles = [
            (at, len(raw) // ROW, tuple(candidates(raw, caps, at)))
            for at, raw in publish(paths, events, w)
        ]
        for d in DELAYS:
            simulate(p["modes"][key(w, d)], bundles, d, paths, caps, ends, hourly)


def next_hour(t):
    """First hh:30 at or after the event, or the common closing read."""
    return min(WEEK, 1800 + ((t - 1800 + 3599) // 3600) * 3600)


def panel(year):
    support = dict.fromkeys(ref.field.SUPPORT, 0)
    stations = []
    for times, raw in ref.field.histories(year, YEARS[year], support):
        values = rhythm.holdout.normalize(raw) if int(year) <= 2021 else raw
        stations.append((times, values))
    require(len(stations) == support["selected"])
    result = {}
    for size in SIZES:
        parts = {k: blank() for k in ("active", "quiet")}
        for i in range(0, len(stations), size):
            group = stations[i : i + size]
            for week in range(4, 24):
                score_week(parts, group, week)
        result[str(size)] = parts
    return result


def totals(doc, size=100, window=170, delay=10, selected=MAIN, active=False):
    """Minutes. active=True includes only group-weeks with a public band change."""
    selected = tuple(selected)
    require(
        type(active) is bool
        and selected
        and len(set(selected)) == len(selected)
        and set(selected) <= set(YEARS)
    )
    require(size in SIZES and window in WINDOWS and delay in DELAYS)
    parts = [
        doc["panels"][y][str(size)][part]
        for y in selected
        for part in (("active",) if active else ("active", "quiet"))
    ]
    counts = {k: sum(p["counts"][k] for p in parts) for k in COUNTS}
    rows = [p["modes"][key(window, delay)] for p in parts]
    t = counts | {k: sum(row[k] for row in rows) for k in FIELDS}
    t["stale"] = t["restarted"] + t["expired"]
    t["bytes"] = t["rows"] * ROW
    t["active_weeks"] = sum(
        doc["panels"][y][str(size)]["active"]["counts"]["weeks"] for y in selected
    )
    t["hourly_requests"] = t["weeks"] * 169
    arms = {"hourly": dict.fromkeys(SCORES, t["hourly_within3h"])}
    for name in ARMS:
        arms[name] = {k: sum(r["arms"][name][k] for r in rows) for k in SCORES}
    for name, a in arms.items():
        a["requests"] = (
            t["hourly_requests"]
            if name == "hourly"
            else t["weeks"] + (t["read_bundles"] if name == "recheck" else 0)
        )
        a["actions"] = a["requests"] + (0 if name == "hourly" else t["sent"])
        a["missed"] = t["episodes"] - a["found"]
        a["late"] = a["found"] - a["within3h"]
        a["paired_target"] = (
            t["hourly_within3h"] > 0
            and 100 * a["both_within3h"] >= 95 * t["hourly_within3h"]
            and 10 * a["actions"] <= t["hourly_requests"]
        )
    return t | {"arms": arms}


def check_part(p, active):
    require(
        set(p) == {"counts", "modes"} and p["modes"].keys() == blank()["modes"].keys()
    )
    c = p["counts"]
    base.counts(c, COUNTS)
    require(
        c["close"] + c["ended"] == c["episodes"] <= c["band_changes"] <= c["all_frames"]
    )
    require(c["close"] <= c["hourly_within3h"] <= c["episodes"])
    require(c["band_changes"] >= c["weeks"] if active else c["band_changes"] == 0)
    for w in WINDOWS:
        first = p["modes"][key(w, 0)]
        for d in DELAYS:
            row = p["modes"][key(w, d)]
            require(set(row) == {*FIELDS, "arms"} and set(row["arms"]) == set(ARMS))
            base.counts({k: row[k] for k in FIELDS}, FIELDS)
            require(all(row[k] == first[k] for k in ("sent", "rows", "published")))
            require(
                row["late_bundles"] <= row["sent"] <= row["rows"] <= c["band_changes"]
            )
            require(row["candidates"] <= row["published"] <= c["episodes"])
            require(
                row["read_bundles"]
                <= min(row["candidates"], row["sent"] - row["late_bundles"])
            )
            require(
                row["same"] + row["restarted"] + row["expired"] == row["candidates"]
            )
            require(
                row["same_changed"] <= row["same"]
                and row["restarted_same"] <= row["restarted"]
            )
            require(
                row["exact3h"] <= row["same3h"] <= row["elapsed3h"] <= row["candidates"]
            )
            require(
                row["exact3h"] <= row["same"] - row["same_changed"]
                and row["same3h"] <= row["same"]
            )
            if not w:
                require(
                    row["published"] == c["episodes"]
                    and row["rows"] == c["band_changes"]
                )
            if not d:
                require(row["same"] == row["candidates"] and not row["same_changed"])
            if w + d <= 180:
                require(row["elapsed3h"] == row["candidates"])
            arms = row["arms"]
            for a in arms.values():
                base.counts(a, SCORES)
                require(c["close"] <= a["found"] <= c["episodes"])
                require(a["both_within3h"] <= a["within3h"] <= a["found"])
                require(a["both_within3h"] <= c["hourly_within3h"])
                require(
                    a["within3h"] + c["hourly_within3h"] - a["both_within3h"]
                    <= c["episodes"]
                )
            for k in SCORES:
                require(arms["exact"][k] <= arms["shadow"][k] <= arms["recheck"][k])
            if not w and not d:
                require(arms["exact"]["within3h"] == c["episodes"])


def check(doc):
    require(set(doc) == {"panels", "reference", "plan", "credit"})
    require(doc["plan"] == PLAN_SHA == hashlib.sha256(PLAN.read_bytes()).hexdigest())
    require(
        doc["panels"].keys() == YEARS.keys()
        and doc["reference"] == density.PIN
        and doc["credit"] == CREDIT
    )
    prior = density.read()
    for year, groups in doc["panels"].items():
        require(set(groups) == set(map(str, SIZES)))
        for size in SIZES:
            parts = groups[str(size)]
            require(set(parts) == {"active", "quiet"})
            for k, p in parts.items():
                check_part(p, k == "active")
            c = totals(doc, size, selected=(year,))
            old = prior["panels"][year][str(size)]["all"]
            for k in ("weeks", "episodes", "ended", "close", "all_frames"):
                require(c[k] == old["counts"][k])
            for k in ("within3h", "requests"):
                require(c["arms"]["hourly"][k] == old["arms"]["hourly"][k])
    return doc


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    require(hashlib.sha256(raw).hexdigest() == PIN and raw == base.canonical(doc))
    return check(doc)


def measure():
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == PLAN_SHA)
    with ProcessPoolExecutor(3, mp_context=get_context("spawn")) as pool:
        panels = dict(zip(YEARS, pool.map(panel, YEARS), strict=True))
    return check(
        {"plan": PLAN_SHA, "reference": density.PIN, "credit": CREDIT, "panels": panels}
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--measure", action="store_true")
    group.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.measure:
        doc = measure()
        with FILE.open("xb") as stream:
            stream.write(base.canonical(doc))
        print(hashlib.sha256(FILE.read_bytes()).hexdigest())
    else:
        doc = read()
        if args.replay:
            require(measure() == doc)
    for selected in (MAIN, EXTRA):
        for size in SIZES:
            for w in WINDOWS:
                for d in DELAYS:
                    t = totals(doc, size, w, d, selected)
                    print(
                        selected[0],
                        size,
                        w,
                        d,
                        t["sent"],
                        t["candidates"],
                        t["same"],
                        t["restarted"],
                        t["expired"],
                        t["same_changed"],
                        t["arms"]["recheck"]["both_within3h"],
                    )
