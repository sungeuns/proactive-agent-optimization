"""Charge advance commitments after public packets, even with no private crossing."""

import argparse
import hashlib
import json
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context

from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_band as band

core, base, ref = band.core, band.base, band.ref
WEEK, MAIN, EXTRA, YEARS, SIZES = (
    core.WEEK,
    band.MAIN,
    band.EXTRA,
    band.YEARS,
    band.SIZES,
)
STEM = ref.field.STEM + "-return"
PLAN = ref.source.ROOT / "research" / f"{STEM}-plan.ko.md"
FILE = ref.source.ROOT / "results/measured" / f"{STEM}.json"
PLAN_SHA = "3ac54ca5bfb5cb3bfbf9e88cd69a82c507317dd3a67a5fcf07d6a46ed12a7d7b"
PIN = "1a01679e9139cdac6c0ff6ee293219422cef01d92aa0cd14873b391bfc7e58ff"
CREDIT = band.CREDIT | {
    "changes": "French diesel notices. Simulated fixed returns after a public packet with silence through the final promised read. Includes all commitments and weekly closes. No actual use or delivery."
}
STEP, DELAY = 10800, 600
WINDOW = STEP - DELAY
PRIMARY = "r1_n2"
RULES = {
    f"r{repeats}_n{minimum}": (repeats, minimum)
    for repeats in (1, 2, 3)
    for minimum in (1, 2, 4, 8)
}
ARMS = (*core.fit.GRIDS, "band_long", "uncapped", *RULES)
COHORTS = {
    "all": ("silent", "other", "public", "eligible"),
    "active": ("other", "public", "eligible"),
    "public": ("public", "eligible"),
    "eligible": ("eligible",),
}
COUNTS = ("weeks", "episodes", "drops", "public_frames")
FIELDS = (
    *core.FIELDS,
    "commits",
    "no_cross_commits",
    "suppressed",
    "risk",
    "risk_late",
    "risk_missed",
)


def blank():
    return {
        "counts": dict.fromkeys(COUNTS, 0),
        "arms": {k: dict.fromkeys(FIELDS, 0) for k in ARMS},
    }


def routes(times, repeats, minimum):
    """Seller clock sees only times of public rows. The first later row opens a new timer."""
    low = stop = last = 0
    end = None
    for i, t in enumerate(times):
        require(last <= t <= WEEK and t > 0)
        last = t
        if end is not None and t > end:
            n = repeats if i - low >= minimum else 0
            yield end, low, i, n
            stop = min(WEEK, end + DELAY + n * STEP) if n else end
            end = None
        if t <= stop:
            continue
        if end is None:
            low = i
            end = min(WEEK, t + WINDOW)
    if end is not None:
        yield end, low, len(times), repeats if len(times) - low >= minimum else 0


def schedule(marked, repeats, minimum):
    """Private flags enable the first read only. An agreed return is unconditional."""
    times = [t for t, _ in marked]
    visits = []
    out = dict.fromkeys(("sent", "frames", "commits", "no_cross_commits"), 0)
    risk = set()
    for sent, lo, hi, n in routes(times, repeats, minimum):
        out["sent"] += 1
        out["frames"] += hi - lo
        arrived = sent + DELAY
        hit = any(x for _, x in marked[lo:hi])
        if hit and arrived < WEEK:
            visits.append(arrived)
        for j in range(1, n + 1):
            when = arrived + j * STEP
            if when < WEEK:
                visits.append(when)
                out["commits"] += 1
                out["no_cross_commits"] += not hit
        if n and not hit:
            # Diagnostics only. The first promise might be replaced by the close.
            next_check = min(WEEK, arrived + STEP)
            for i in range(hi, len(times)):
                if times[i] >= arrived:
                    break
                if marked[i][1] and next_check - times[i] > STEP:
                    risk.add(times[i])
    out["suppressed"] = len(marked) - out["frames"]
    visits.append(WEEK)
    require(visits == sorted(set(visits)))
    return visits, out, risk


def grade(spans, hits, marked, repeats, minimum):
    visits, cost, risk = schedule(marked, repeats, minimum)
    r = core.result(spans, visits, hits) | cost
    r["operations"] = r["sent"] + r["requests"]
    r.update(risk=0, risk_late=0, risk_missed=0)
    if risk:
        for a, b in spans:
            if a in risk:
                status = core.fit.outcome(a, b, visits)
                require(status in ("late", "missed"))
                r["risk"] += 1
                r["risk_" + status] += 1
    return r


def add(target, counts, arms):
    for k, n in counts.items():
        target["counts"][k] += n
    for name, row in arms.items():
        dest = target["arms"][name]
        for k, n in row.items():
            dest[k] += n


def evaluate(parts, edits, bounds, caps):
    drops = [x for x in edits if x[2] > x[3]]
    public = core.publish(drops, bounds)
    marked = core.pairs(public, caps)
    spans = core.episodes(edits, caps)
    require(sum(c for _, c in marked) == len(spans))
    hits = {k: core.grade(spans, v)[0] for k, v in core.fit.GRIDS.items()}
    arms = {k: core.result(spans, v, hits) for k, v in core.fit.GRIDS.items()}
    checks, sent, skipped = core.fit.schedule(marked, *core.SETTINGS["long"])
    arms["band_long"] = core.result(spans, checks, hits, sent, skipped, len(public))
    arms["uncapped"] = grade(spans, hits, marked, 0, 1)
    for k, (repeats, minimum) in RULES.items():
        arms[k] = grade(spans, hits, marked, repeats, minimum)
    which = (
        "eligible" if spans else "public" if public else "other" if drops else "silent"
    )
    add(
        parts[which],
        {
            "weeks": 1,
            "episodes": len(spans),
            "drops": len(drops),
            "public_frames": len(public),
        },
        arms,
    )


def panel(year):
    support = dict.fromkeys(ref.field.SUPPORT, 0)
    stations = []
    for times, raw in ref.field.histories(year, YEARS[year], support):
        stations.append(
            (times, band.rhythm.holdout.normalize(raw) if int(year) <= 2021 else raw)
        )
    require(len(stations) == support["selected"])
    result = {}
    for size in SIZES:
        parts = {k: blank() for k in COHORTS["all"]}
        for i in range(0, len(stations), size):
            group = stations[i : i + size]
            anchors = [p[0] for _, p in group]
            require(min(anchors) > 22)
            bounds = [(p - 22, p - 18) for p in anchors]
            caps = [p - 20 for p in anchors]
            for week in range(4, 24):
                evaluate(parts, band.events(group, week), bounds, caps)
        result[str(size)] = parts
    return result


def totals(doc, size=500, selected=MAIN, cohort="all"):
    """Weekly subsets are classified on original, unsuppressed activity."""
    require(size in SIZES and cohort in COHORTS)
    into = blank()
    for year in selected:
        for tag in COHORTS[cohort]:
            row = doc["panels"][year][str(size)][tag]
            add(into, row["counts"], row["arms"])
    arms = into["arms"]
    for row in arms.values():
        for grid in core.fit.GRIDS:
            target = arms[grid]
            ok = (
                target["within3h"] > 0
                and 100 * row["paired_" + grid] >= 95 * target["within3h"]
            )
            row[grid + "_95"] = ok
            for factor in (10, 100):
                row[f"{grid}_{factor}x"] = (
                    ok and factor * row["operations"] <= target["requests"]
                )
    return into["counts"] | {"arms": arms}


def check(doc):
    require(set(doc) == {"plan", "credit", "reference", "panels"})
    require(doc["plan"] == PLAN_SHA == hashlib.sha256(PLAN.read_bytes()).hexdigest())
    require(
        doc["credit"] == CREDIT
        and doc["reference"] == band.PIN
        and doc["panels"].keys() == YEARS.keys()
    )
    old = band.read()
    for y, panels in doc["panels"].items():
        require(set(panels) == set(map(str, SIZES)))
        for size, parts in panels.items():
            require(set(parts) == set(COHORTS["all"]))
            prior = old["panels"][y][size]["all"]
            agg = totals(doc, int(size), (y,))
            for k in ("episodes", "weeks"):
                require(agg[k] == prior["counts"][k])
            require(agg["drops"] == prior["arms"]["full_long"]["frames"])
            for name in (*core.fit.GRIDS, "band_long"):
                require(
                    all(
                        agg["arms"][name][k] == n
                        for k, n in prior["arms"][name].items()
                    )
                )
            for tag, part in parts.items():
                c = part["counts"]
                a = part["arms"]
                base.counts(c, COUNTS)
                require(c["episodes"] <= c["public_frames"] <= c["drops"])
                require(tag == "eligible" or not c["episodes"])
                require(tag in ("eligible", "public") or not c["public_frames"])
                require(tag != "silent" or not c["drops"])
                require(set(a) == set(ARMS))
                for key, r in a.items():
                    base.counts(r, FIELDS)
                    require(r["operations"] == r["sent"] + r["requests"])
                    require(r["within3h"] + r["missed"] + r["late"] == c["episodes"])
                    for grid in core.fit.GRIDS:
                        both = r["paired_" + grid]
                        require(both <= min(a[grid]["within3h"], r["within3h"]))
                        require(
                            a[grid]["within3h"] + r["within3h"] - both <= c["episodes"]
                        )
                    if key in core.fit.GRIDS:
                        require(r["requests"] == len(core.fit.GRIDS[key]) * c["weeks"])
                        continue
                    require(r["frames"] + r["suppressed"] == c["public_frames"])
                    require(r["sent"] <= r["frames"])
                    require(r["no_cross_commits"] <= r["commits"])
                    require(
                        c["weeks"] + r["commits"]
                        <= r["requests"]
                        <= c["weeks"] + r["commits"] + r["sent"]
                    )
                    require(r["risk"] == r["risk_late"] + r["risk_missed"])
                    require(
                        r["risk_late"] <= r["late"] and r["risk_missed"] <= r["missed"]
                    )
                    if key in RULES:
                        require(r["commits"] <= RULES[key][0] * r["sent"])
                orig, uncapped = a["band_long"], a["uncapped"]
                require(
                    uncapped["requests"] == orig["requests"] + orig["skipped"]
                    and uncapped["sent"] == orig["sent"]
                )
                if not orig["skipped"]:
                    require(orig == uncapped)
    return doc


def measure():
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == PLAN_SHA)
    with ProcessPoolExecutor(3, mp_context=get_context("spawn")) as pool:
        panels = dict(zip(YEARS, pool.map(panel, YEARS), strict=True))
    return check(
        {"plan": PLAN_SHA, "credit": CREDIT, "reference": band.PIN, "panels": panels}
    )


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    require(hashlib.sha256(raw).hexdigest() == PIN and base.canonical(doc) == raw)
    return check(doc)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    actions = p.add_mutually_exclusive_group()
    for flag in ("measure", "replay", "verify"):
        actions.add_argument("--" + flag, action="store_true")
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
    for selection in (MAIN, EXTRA):
        for size in SIZES:
            print(selection, size, totals(result, size, selection)["arms"][PRIMARY])
