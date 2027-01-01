"""Continuous local display decisions with a known opening and no actual display.

A read-synchronized range history and a delayed packet log are different data
sources. Each policy uses only information available at its simulated read.
Weekly wake budgets reset. Offer identities and private state do not.
"""

import argparse
import hashlib
import json
from bisect import bisect_left, bisect_right
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from itertools import pairwise
from multiprocessing import get_context

from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_band as band

ref, base, rhythm = band.ref, band.base, band.rhythm
MAIN, EXTRA, YEARS, SIZES = band.MAIN, band.EXTRA, band.YEARS, band.SIZES
WEEK = band.core.WEEK
START = base.START + 4 * WEEK
STEM = ref.field.STEM + "-display-id"
PLAN = ref.source.ROOT / "research" / f"{STEM}-plan.ko.md"
FILE = ref.source.ROOT / "results/measured" / f"{STEM}.json"
PLAN_SHA = "7c48de9d92fcb3c7e3330123889cbf049775c87e42f8994e005e32809a2593aa"
PIN = "ada17e917b8a1b7c308426abe64f402a19e4cfbfb356064c4a42337f31c6b2cf"
CREDIT = band.CREDIT | {
    "changes": "French diesel notices, one simulated 20-week enrollment. Repeated and ambiguous local display decisions. No real notifications."
}
SCHEDULES = ("hourly", "three", "band_hour", "band_long")
COUNTS = ("stations", "catalogs", "weeks", "episodes", "initial_active")
TRAFFIC = ("requests", "sent", "frames", "skipped")
OPPORTUNITIES = ("reachable", "within3h", "hidden", "same_reentry", "same_carry")
FIELDS = (
    "displays",
    "preexisting",
    "hits",
    "within3h",
    "once",
    "once_within3h",
    "repeated",
    "duplicates",
    "changed_duplicates",
    "wrong_origin",
    "correct_once",
    "same_hits",
    "same_once",
)


def arm(delayed=False):
    names = ("every", "edge", "ttl24", "proof") + (("packet",) if delayed else ())
    return dict.fromkeys(TRAFFIC + OPPORTUNITIES, 0) | {
        "methods": {k: dict.fromkeys(FIELDS, 0) for k in names}
    }


def blank():
    return {
        "counts": dict.fromkeys(COUNTS, 0),
        "arms": {k: arm(k.startswith("band")) for k in SCHEDULES},
    }


def schedule(public, caps, wait):
    """Return reads and actual delivery times. Late arrivals never trigger a wake."""
    sent = 0
    visits = []
    log = defaultdict(list)
    for w, week in enumerate(public):
        deadline = 0
        valid = False
        times = []
        for t, i, old, new in week:
            if t > deadline:
                deadline = min(t + wait * 60, WEEK)
                sent += 1
                valid = False
            if old > caps[i] >= new:
                arrival = deadline + 600
                log[i].append((w * WEEK + arrival, w * WEEK + t))
                if not valid and arrival < WEEK:
                    times.append(arrival)
                valid = True
        visits.extend(w * WEEK + t for t in times[:56])
        visits.append((w + 1) * WEEK)
    # Cross-check against the existing scheduling model, including saturated weeks.
    expected = [
        band.core.fit.schedule(band.core.pairs(week, caps), wait, 600, 56)
        for week in public
    ]
    require(
        [w * WEEK + t for w, (ticks, _, _) in enumerate(expected) for t in ticks]
        == visits
    )
    require(sum(n for _, n, _ in expected) == sent)
    return visits, sent, sum(k for _, _, k in expected), log


def evidence(reads, log):
    """Newest crossing *available* at a read. Older entries in a batch collapse."""
    by_read = {}
    for arrived, origin in log:
        require(0 < origin <= arrived)
        i = bisect_left(reads, arrived)
        if i < len(reads):
            by_read[i] = max(origin, by_read.get(i, 0))
    return by_read


def score(row, path, cap, reads, history, received=None):
    """One SKU. Compress equal-price read runs, keeping all display counts.

    path is the complete price path from enrollment. history and received
    supply the original private crossing seconds from public records. Only
    the latter waits for packet delivery. True identities never drive a policy.
    """
    # Open and close once over the entire enrollment. An opening in budget
    # does not start an episode. Append a synthetic exit after the last read.
    starts, truth = [0], []
    active = None
    for (_, old), (t, new) in pairwise([*path, (reads[-1] + 1, cap + 1)]):
        if old > cap >= new:
            starts.append(t)
            active = t
        elif active is not None and new > cap:
            truth.append((active, t))
            active = None
    seen = {}
    for t, end in truth:
        read = reads[bisect_left(reads, t)]
        if read < end:
            seen[t] = read
    row["reachable"] += len(seen)
    row["within3h"] += sum(at - t <= 10800 for t, at in seen.items())
    emitted = {k: {} for k in row["methods"]}

    def record(name, origin, at, value, count=1, wrong=False):
        method = row["methods"][name]
        method["displays"] += count
        method["wrong_origin"] += int(wrong)
        if not origin:
            method["preexisting"] += count
            return
        if origin in emitted[name]:
            saved = emitted[name][origin]
            if value != saved[2]:
                method["changed_duplicates"] += count
            saved[0] += count
            saved[3] |= wrong
        else:
            emitted[name][origin] = [count, at, value, wrong]

    proof = evidence(reads, ((t, t) for t in history))
    arrivals = evidence(reads, received) if received is not None else {}
    previous = path[0][1]
    last_display = {}
    same = set()
    latest = shown = packet = used = 0
    left = 0
    for (t, price), (end, _) in pairwise([*path, (reads[-1] + 1, 0)]):
        right = bisect_left(reads, end, left)
        if left == right:
            continue
        at = reads[left]
        latest = max(latest, proof.get(left, 0))
        if price <= cap:
            origin = starts[bisect_right(starts, at) - 1]
            if origin and seen[origin] == at and previous <= cap:
                row["hidden"] += 1
                if previous == price:
                    same.add(origin)
            row["same_carry"] += (
                right - left - int(previous != price or (origin and seen[origin] == at))
            )
            record("every", origin, at, price, right - left)
            if previous > cap:
                record("edge", origin, at, price)
            j = bisect_left(reads, last_display.get(price, -86400) + 86400, left, right)
            while j < right:
                last_display[price] = reads[j]
                record("ttl24", origin, reads[j], price)
                j = bisect_left(reads, reads[j] + 86400, j + 1, right)
            if latest > shown:
                record("proof", origin, at, price, wrong=latest != origin)
                shown = latest
        if received is not None:
            for j in range(left, right):
                packet = max(packet, arrivals.get(j, 0))
                if price <= cap and packet > used:
                    record("packet", origin, reads[j], price, wrong=packet != origin)
                    used = packet
        previous = price
        left = right
    row["same_reentry"] += len(same)
    for key, events in emitted.items():
        m = row["methods"][key]
        for origin, (count, at, _, wrong) in events.items():
            require(origin in seen and at >= seen[origin])
            quick = at - origin <= 10800
            m["hits"] += 1
            m["within3h"] += quick
            m["once"] += count == 1
            m["once_within3h"] += count == 1 and quick
            m["correct_once"] += count == 1 and not wrong
            m["repeated"] += count > 1
            m["duplicates"] += count - 1
            m["same_hits"] += origin in same
            m["same_once"] += origin in same and count == 1


def store(row, stations):
    c = row["counts"]
    c["stations"] += len(stations)
    c["catalogs"] += 1
    c["weeks"] += 20
    caps = [prices[0] - 20 for _, prices in stations]
    bounds = [(cap - 2, cap + 2) for cap in caps]
    histories = defaultdict(list)
    public = []
    paths = []
    for i, (times, prices) in enumerate(stations):
        j = bisect_right(times, START) - 1
        require(j >= 0)
        c["initial_active"] += prices[j] <= caps[i]
        paths.append([(0, prices[j])])
    for w in range(20):
        edits = band.events(stations, w + 4)
        for t, i, old, new in edits:
            require(paths[i][-1][1] == old)
            paths[i].append((w * WEEK + t, new))
            c["episodes"] += old > caps[i] >= new
        week = band.core.publish(edits, bounds)
        public.append(week)
        for t, i, old, new in week:
            if old > caps[i] >= new:
                histories[i].append(w * WEEK + t)
    for name, a in row["arms"].items():
        packets = None
        if name in band.core.fit.GRIDS:
            reads = [w * WEEK + t for w in range(20) for t in band.core.fit.GRIDS[name]]
        else:
            reads, sent, skipped, packets = schedule(
                public, caps, 60 if name == "band_hour" else 170
            )
            a["sent"] += sent
            a["skipped"] += skipped
            a["frames"] += sum(map(len, public))
        a["requests"] += len(reads)
        for i, path in enumerate(paths):
            score(
                a,
                path,
                caps[i],
                reads,
                histories[i],
                packets[i] if packets is not None else None,
            )


def panel(year):
    support = dict.fromkeys(ref.field.SUPPORT, 0)
    stations = []
    for times, raw in ref.field.histories(year, YEARS[year], support):
        prices = rhythm.holdout.normalize(raw) if int(year) <= 2021 else raw
        stations.append((times, prices))
    require(len(stations) == support["selected"])
    result = {}
    for n in SIZES:
        row = blank()
        for start in range(0, len(stations), n):
            store(row, stations[start : start + n])
        result[str(n)] = row
    return result


def totals(doc, size=500, selected=MAIN):
    result = blank()
    c, arms = result["counts"], result["arms"]
    for year in selected:
        row = doc["panels"][year][str(size)]
        for k, v in row["counts"].items():
            c[k] += v
        for name, a in arms.items():
            src = row["arms"][name]
            for k in TRAFFIC + OPPORTUNITIES:
                a[k] += src[k]
            for method, m in a["methods"].items():
                for k, v in src["methods"][method].items():
                    m[k] += v
    for a in arms.values():
        a["unreachable"] = c["episodes"] - a["reachable"]
        for m in a["methods"].values():
            m["avoidable_misses"] = a["reachable"] - m["hits"]
            m["missed"] = c["episodes"] - m["hits"]
    return c | {"arms": arms}


def validate(row, old):
    require(set(row) == {"counts", "arms"} and set(row["arms"]) == set(SCHEDULES))
    c = row["counts"]
    base.counts(c, COUNTS)
    require(all(c[k] == old["counts"][k] for k in COUNTS if k != "initial_active"))
    require(c["initial_active"] <= c["stations"])
    for name, a in row["arms"].items():
        base.counts(
            {k: v for k, v in a.items() if k != "methods"}, TRAFFIC + OPPORTUNITIES
        )
        prev = old["arms"][name]
        require(all(a[k] == prev[k] for k in TRAFFIC + ("within3h",)))
        require(a["reachable"] == prev["within3h"] + prev["late"])
        require(a["same_reentry"] <= a["hidden"] <= a["reachable"])
        methods = a["methods"]
        require(methods.keys() == blank()["arms"][name]["methods"].keys())
        for key, m in methods.items():
            base.counts(m, FIELDS)
            require(m["hits"] == m["once"] + m["repeated"] <= a["reachable"])
            require(m["once_within3h"] <= m["within3h"] <= a["within3h"])
            require(m["displays"] == m["preexisting"] + m["hits"] + m["duplicates"])
            require(m["same_once"] <= m["same_hits"] <= a["same_reentry"])
            require(
                m["repeated"] <= m["duplicates"]
                and m["changed_duplicates"] <= m["duplicates"]
            )
            require(m["correct_once"] <= m["once"] and m["once_within3h"] <= m["once"])
            require(m["once"] - m["correct_once"] <= m["wrong_origin"] <= m["displays"])
            if key != "packet":
                require(m["wrong_origin"] == 0)
            if key in ("edge", "proof"):
                require(m["duplicates"] == m["preexisting"] == 0)
            if key in ("every", "proof"):
                require(m["hits"] == a["reachable"] and m["within3h"] == a["within3h"])
                require(m["same_hits"] == a["same_reentry"])
        require(methods["edge"]["hits"] == a["reachable"] - a["hidden"])
        require(methods["edge"]["same_hits"] == 0)


def check(doc):
    require(set(doc) == {"plan", "reference", "credit", "panels"})
    require(doc["plan"] == PLAN_SHA == hashlib.sha256(PLAN.read_bytes()).hexdigest())
    require(doc["credit"] == CREDIT and doc["reference"] == band.PIN)
    require(doc["panels"].keys() == YEARS.keys())
    previous = band.read()["panels"]
    for year, sizes in doc["panels"].items():
        require(set(sizes) == set(map(str, SIZES)))
        for size, row in sizes.items():
            validate(row, previous[year][size]["all"])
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
        {"plan": PLAN_SHA, "credit": CREDIT, "reference": band.PIN, "panels": panels}
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--measure", action="store_true")
    group.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.measure:
        data = measure()
        with FILE.open("xb") as stream:
            stream.write(base.canonical(data))
        print(hashlib.sha256(FILE.read_bytes()).hexdigest())
    else:
        data = read()
        if args.replay:
            require(measure() == data)
    for years in (MAIN, EXTRA):
        for size in SIZES:
            result = totals(data, size, years)
            for name, a in result["arms"].items():
                print(
                    len(years),
                    size,
                    name,
                    a["reachable"],
                    a["hidden"],
                    a["same_reentry"],
                    [m["once"] for m in a["methods"].values()],
                )
