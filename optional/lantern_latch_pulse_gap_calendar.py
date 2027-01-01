"""Learn next week's guaranteed public reads from four past weeks of public slots."""

import argparse
import hashlib
import json
from bisect import bisect_left
from collections import deque
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context

from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_return as prior

band, core, base, ref = prior.band, prior.core, prior.base, prior.ref
WEEK, MAIN, EXTRA, YEARS, SIZES = (
    prior.WEEK,
    prior.MAIN,
    prior.EXTRA,
    prior.YEARS,
    prior.SIZES,
)
STEM = ref.field.STEM + "-calendar"
PLAN = ref.source.ROOT / "research" / f"{STEM}-plan.ko.md"
FILE = ref.source.ROOT / "results/measured" / f"{STEM}.json"
PLAN_SHA = "8f70c12463b67c7ae3576c4c57fde21d91641d5e088ddcf7ace2e0b40e501028"
PIN = "c4f9489230147058c605d5b386d2bd7f893f48afbc284e33a15ab346e87cb358"
CREDIT = band.CREDIT | {
    "changes": "French diesel prices. Simulated 56-bit weekly plans learned from prior public activity. No actual communication, users or alerts."
}
STEP, WINDOW = 10800, 10200
PRIMARY = "weekday3"
RULES = ("weekday2", "weekday3", "weekday4", "pooled50", "pooled60", "pooled75")
ARMS = (*core.fit.GRIDS, "band_long", "close_only", *RULES)
COHORTS = (*prior.COHORTS, "low")
COUNTS = (*prior.COUNTS, "busy_slots")
FIELDS = (
    *core.FIELDS,
    "fixed",
    "empty_public",
    "empty_private",
    "suppressed",
    "mask_bytes",
)


def slots(marked):
    return frozenset((t - 1) // STEP for t, _ in marked)


def calendars(history):
    """The four weekly sets must describe the unfiltered seller ledger."""
    require(len(history) == 4)
    same = [0] * 56
    pooled = [0] * 8
    for week in history:
        for i in week:
            require(0 <= i < 56)
            same[i] += 1
            pooled[i % 8] += 1
    plans = {"close_only": frozenset()}
    for count in (2, 3, 4):
        plans[f"weekday{count}"] = frozenset(i for i in range(55) if same[i] >= count)
    for rate in (50, 60, 75):
        plans[f"pooled{rate}"] = frozenset(
            i for i in range(55) if pooled[i % 8] * 100 >= rate * 28
        )
    return plans


def schedule(marked, fixed):
    """A pending publication survives a later scheduled read, even in its cell."""
    require(all(0 <= i < 55 for i in fixed))
    planned = fixed | {55}
    ticks = sorted((i + 1) * STEP for i in planned)
    packets = []
    end = frames = last = 0
    for t, match in marked:
        require(0 < t <= WEEK and t >= last)
        last = t
        if (t - 1) // STEP in planned:
            continue
        if t > end:
            # Only an already announced read may cancel an otherwise new timer.
            if ticks[bisect_left(ticks, t)] <= t + STEP:
                continue
            end = t + WINDOW
            packets.append([t + STEP, False])
        frames += 1
        packets[-1][1] |= match
    # At receipt consult private crossings even if a quote has since expired.
    requested = [t for t, match in packets if match]
    available = 56 - len(fixed)
    visits = sorted(ticks + requested[:available])
    require(len(visits) == len(set(visits)) and visits[-1] == WEEK)
    return visits, len(packets), frames, max(0, len(requested) - available)


def blank():
    return {
        "counts": dict.fromkeys(COUNTS, 0),
        "arms": {k: dict.fromkeys(FIELDS, 0) for k in ARMS},
    }


def week(edits, bounds, caps, previous):
    # Freeze masks before deriving or scoring any activity this week.
    plans = calendars(previous) if len(previous) == 4 else None
    drops = [e for e in edits if e[2] > e[3]]
    events = core.publish(drops, bounds)
    public = frozenset((t - 1) // STEP for t, *_ in events)
    previous.append(public)
    if plans is None:
        return None
    marked = core.pairs(events, caps)
    spans = core.episodes(edits, caps)
    require(sum(flag for _, flag in marked) == len(spans))
    private = slots([(t, v) for t, v in marked if v])
    hits = {k: core.grade(spans, v)[0] for k, v in core.fit.GRIDS.items()}
    arms = {k: core.result(spans, v, hits) for k, v in core.fit.GRIDS.items()}
    visits, sent, skipped = core.fit.schedule(marked, *core.SETTINGS["long"])
    arms["band_long"] = core.result(spans, visits, hits, sent, skipped, len(marked))
    for key, fixed in plans.items():
        visits, sent, frames, skipped = schedule(marked, fixed)
        arms[key] = core.result(spans, visits, hits, sent, skipped, frames) | {
            "fixed": len(fixed),
            "empty_public": len(fixed - public),
            "empty_private": len(fixed - private),
            "suppressed": len(marked) - frames,
            "mask_bytes": 7 if key in RULES else 0,
        }
    c = {
        "weeks": 1,
        "episodes": len(spans),
        "drops": len(drops),
        "public_frames": len(events),
        "busy_slots": len(public),
    }
    return c, arms


def store(rows, group):
    anchors = [p[0] for _, p in group]
    require(min(anchors) > 22)
    bounds = [(p - 22, p - 18) for p in anchors]
    caps = [p - 20 for p in anchors]
    history = deque(maxlen=4)
    for w in range(24):
        scored = week(band.events(group, w), bounds, caps, history)
        if scored is None:
            continue
        c, arms = scored
        tag = (
            "eligible"
            if c["episodes"]
            else "public"
            if c["public_frames"]
            else "other"
            if c["drops"]
            else "silent"
        )
        prior.add(rows[tag], c, arms)
        if c["busy_slots"] <= 3:
            prior.add(rows["low"], c, arms)


def panel(year):
    support = dict.fromkeys(ref.field.SUPPORT, 0)
    stations = []
    for times, raw in ref.field.histories(year, YEARS[year], support):
        stations.append(
            (times, band.rhythm.holdout.normalize(raw) if int(year) <= 2021 else raw)
        )
    require(len(stations) == support["selected"])
    years = {}
    for size in SIZES:
        rows = {k: blank() for k in (*prior.COHORTS["all"], "low")}
        for i in range(0, len(stations), size):
            store(rows, stations[i : i + size])
        years[str(size)] = rows
    return years


def totals(doc, size=500, selected=MAIN, cohort="all"):
    require(size in SIZES and cohort in COHORTS)
    into = blank()
    for year in selected:
        for tag in ("low",) if cohort == "low" else prior.COHORTS[cohort]:
            row = doc["panels"][year][str(size)][tag]
            prior.add(into, row["counts"], row["arms"])
    arms = into["arms"]
    for row in arms.values():
        for grid in core.fit.GRIDS:
            control = arms[grid]
            ok = (
                control["within3h"] > 0
                and 100 * row["paired_" + grid] >= 95 * control["within3h"]
            )
            row[grid + "_95"] = ok
            for n in (10, 100):
                row[f"{grid}_{n}x"] = (
                    ok and n * row["operations"] <= control["requests"]
                )
    return into["counts"] | {"arms": arms}


def check(doc):
    require(set(doc) == {"credit", "plan", "reference", "panels"})
    require(doc["plan"] == PLAN_SHA == hashlib.sha256(PLAN.read_bytes()).hexdigest())
    require(
        doc["reference"] == prior.PIN
        and doc["credit"] == CREDIT
        and doc["panels"].keys() == YEARS.keys()
    )
    refdoc = prior.read()
    for y, panels in doc["panels"].items():
        require(set(panels) == set(map(str, SIZES)))
        for size, parts in panels.items():
            require(set(parts) == {*prior.COHORTS["all"], "low"})
            for tag, part in parts.items():
                c, a = part["counts"], part["arms"]
                require(set(a) == set(ARMS))
                base.counts(c, COUNTS)
                require(c["episodes"] <= c["public_frames"] <= c["drops"])
                require(
                    c["busy_slots"]
                    <= min(c["public_frames"], (3 if tag == "low" else 56) * c["weeks"])
                )
                if tag != "low":
                    old = refdoc["panels"][y][size][tag]
                    require(all(old["counts"][k] == c[k] for k in prior.COUNTS))
                    for key in (*core.fit.GRIDS, "band_long"):
                        require(
                            all(old["arms"][key][k] == a[key][k] for k in core.FIELDS)
                        )
                for key, r in a.items():
                    base.counts(r, FIELDS)
                    require(r["operations"] == r["requests"] + r["sent"])
                    require(r["within3h"] + r["late"] + r["missed"] == c["episodes"])
                    for grid in core.fit.GRIDS:
                        n = r["paired_" + grid]
                        require(n <= min(r["within3h"], a[grid]["within3h"]))
                        require(
                            r["within3h"] + a[grid]["within3h"] - n <= c["episodes"]
                        )
                    if key in core.fit.GRIDS:
                        require(r["requests"] == len(core.fit.GRIDS[key]) * c["weeks"])
                        continue
                    require(r["frames"] + r["suppressed"] == c["public_frames"])
                    require(
                        r["requests"] - r["fixed"] - c["weeks"] + r["skipped"]
                        <= r["sent"]
                        <= r["frames"]
                    )
                    require(r["fixed"] + c["weeks"] <= r["requests"] <= 57 * c["weeks"])
                    require(r["empty_public"] <= r["empty_private"] <= r["fixed"])
                    require(r["mask_bytes"] == (7 * c["weeks"] if key in RULES else 0))
            all_rows = totals(doc, int(size), (y,))
            low = parts["low"]
            require(all(low["counts"][k] <= all_rows[k] for k in COUNTS))
            for key, row in low["arms"].items():
                require(all(row[k] <= all_rows["arms"][key][k] for k in FIELDS))
    return doc


def measure():
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == PLAN_SHA)
    with ProcessPoolExecutor(3, mp_context=get_context("spawn")) as pool:
        panels = dict(zip(YEARS, pool.map(panel, YEARS), strict=True))
    return check(
        {"credit": CREDIT, "plan": PLAN_SHA, "reference": prior.PIN, "panels": panels}
    )


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    require(hashlib.sha256(raw).hexdigest() == PIN and base.canonical(doc) == raw)
    return check(doc)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    group = p.add_mutually_exclusive_group()
    for opt in ("measure", "replay", "verify"):
        group.add_argument("--" + opt, action="store_true")
    args = p.parse_args()
    if args.measure:
        result = measure()
        with FILE.open("xb") as out:
            out.write(base.canonical(result))
        print(hashlib.sha256(FILE.read_bytes()).hexdigest())
    else:
        result = read()
        if args.replay:
            require(measure() == result)
    for selected in (MAIN, EXTRA):
        print(selected, totals(result, 500, selected)["arms"][PRIMARY])
