"""Offline comparison of per-item and per-device weekly query budgets."""

import argparse
import hashlib
import json
from concurrent.futures import ProcessPoolExecutor
from itertools import pairwise
from multiprocessing import get_context

from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_years as years

early, field, base, source = years.early, years.field, years.base, years.source
WEEK = early.WEEK
STEM = field.STEM + "-shared"
PLAN = source.ROOT / "research" / f"{STEM}-plan.ko.md"
FILE = source.ROOT / "results/measured" / f"{STEM}.json"
PLAN_SHA = "a00cf538d810aac223f83c8381de1dbb1561b561f8a90b6d1328fdbbc572ce49"
PIN = "52086c9584105a6a5d435b12fef53d419516b10668bd48fe187647463b6f3f04"
YEARS = early.h.YEARS | years.YEARS
CREDIT = years.CREDIT | {
    "archives": early.CREDIT["archives"] | years.CREDIT["archives"],
    "changes": "Simulated weekly portfolios from French diesel observations. Per-device probe quotas, no real watch lists or notifications.",
}
SIZES = (1, 5, 20, 100)
POLICIES = ("solo", "pool", "guard")
FIELDS = ("wakes", "recovered", "gained", "lost", "starved", "peak")


def choose(arrivals, policy):
    """Spend in arrival order. Equal timestamps follow stable watch-list order."""
    require(policy in POLICIES and 1 <= len(arrivals) <= max(SIZES))
    if policy == "solo":
        return [times[:4] for times in arrivals]
    keep = int(policy == "guard")
    selected = [times[:keep] for times in arrivals]
    queue = sorted((t, i) for i, times in enumerate(arrivals) for t in times[keep:])
    for t, i in queue[: (4 - keep) * len(arrivals)]:
        selected[i].append(t)
    return selected


def layouts(n):
    for size in SIZES:
        yield str(size), [range(i, min(i + size, n)) for i in range(0, n, size)]
        if size != 1:
            count = (n + size - 1) // size
            yield f"stride{size}", [range(i, n, count) for i in range(count)]


def tally(row, arrivals, spans):
    """Only count episodes gone by close. Compare exact identities within each SKU."""
    baseline = {}
    for policy in POLICIES:
        arm = row[policy]
        chosen = choose(arrivals, policy)
        used = sum(map(len, chosen))
        require(used <= 4 * len(arrivals))
        arm["wakes"] += used
        arm["peak"] = max(arm["peak"], max(map(len, chosen)))
        for i, times in enumerate(chosen):
            if not arrivals[i]:
                continue
            arm["starved"] += not times
            hits = {a for a, b in spans[i] if any(a <= t < b for t in times)}
            arm["recovered"] += len(hits)
            if policy == "solo":
                baseline[i] = hits
            else:
                original = baseline[i]
                arm["gained"] += len(hits - original)
                arm["lost"] += len(original - hits)


def panel(year):
    support = dict.fromkeys(field.SUPPORT, 0)
    paths = []
    for times, raw in field.histories(year, YEARS[year], support):
        prices = years.normalize(year, raw) if year in years.YEARS else raw
        paths.append((times, prices))
    groups = dict(layouts(len(paths)))
    result = {
        mode: {
            name: {pol: dict.fromkeys(FIELDS, 0) for pol in POLICIES} for name in groups
        }
        for mode in early.MODES
    }
    for week in range(24):
        # Sparse by SKU. An empty slot still adds four units of device capacity.
        ready = {mode: {} for mode in early.MODES}
        for i, (times, prices) in enumerate(paths):
            path = years.events.week(times, prices, base.START + week * WEEK)
            cap = prices[0] - 20
            crossings = [(t, a, b) for (_, a), (t, b) in pairwise(path) if a > cap >= b]
            if not crossings:
                continue
            spans = [(a, b) for a, b in early.intervals(path, cap) if b <= WEEK]
            for mode, out in ready.items():
                hits, _ = early.delivery(crossings, week, mode)
                if hits:
                    out[i] = ([t for t, _, _ in hits], spans)
        for mode, data in ready.items():
            for name, chunks in groups.items():
                for indices in chunks:
                    if not any(i in data for i in indices):
                        continue
                    items = [data.get(i, ([], [])) for i in indices]
                    tally(
                        result[mode][name], [x for x, _ in items], [s for _, s in items]
                    )
    return result


def totals(doc, mode="now", name="20", selected=tuple(YEARS)):
    def collect(policy, key):
        values = [doc["panels"][year][mode][name][policy][key] for year in selected]
        return (max if key == "peak" else sum)(values)

    return {pol: {k: collect(pol, k) for k in FIELDS} for pol in POLICIES}


def check(doc):
    require(set(doc) == {"plan", "credit", "reference", "panels"})
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == PLAN_SHA == doc["plan"])
    require(doc["reference"] == [early.PIN, years.PIN] and doc["credit"] == CREDIT)
    ref = early.read()
    ref["panels"].update(years.read()["panels"])
    require(doc["panels"].keys() == YEARS.keys())
    for year, panel in doc["panels"].items():
        require(panel.keys() == early.MODES.keys())
        for mode, rows in panel.items():
            prior = early.totals(ref, 4, mode, years=(year,))
            control = prior["arms"]["private"]
            require(rows.keys() == dict(layouts(prior["stations"])).keys())
            for name, row in rows.items():
                require(set(row) == set(POLICIES))
                solo = row["solo"]
                require(solo == rows["1"]["solo"])
                require(all(solo[k] == control[k] for k in ("wakes", "recovered")))
                require(
                    solo["peak"] <= 4
                    and not (solo["gained"] or solo["lost"] or solo["starved"])
                )
                require(row["guard"]["starved"] == 0)
                size = int(name.removeprefix("stride"))
                for p, arm in row.items():
                    base.counts(arm, FIELDS)
                    if size == 1:
                        require(arm == solo)
                    require(arm["peak"] <= min(arm["wakes"], 4 * size))
                    require(
                        arm["wakes"]
                        <= min(prior["received"] - prior["late"], 4 * prior["visits"])
                    )
                    require(
                        arm["recovered"]
                        == solo["recovered"] + arm["gained"] - arm["lost"]
                    )
                    require(arm["recovered"] <= min(prior["ended"], arm["wakes"]))
                    require(
                        arm["lost"] <= solo["recovered"]
                        and arm["gained"] <= arm["recovered"]
                    )
                    require(arm["starved"] <= prior["visits"])
                    if p == "pool":
                        require(
                            arm["wakes"] >= max(solo["wakes"], row["guard"]["wakes"])
                        )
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
        {
            "plan": PLAN_SHA,
            "credit": CREDIT,
            "reference": [early.PIN, years.PIN],
            "panels": panels,
        }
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
    print(totals(doc))
