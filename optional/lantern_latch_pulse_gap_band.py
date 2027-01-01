"""Public total ranges on eight annual histories. Replays require local archives."""

import argparse
import hashlib
import json
from concurrent.futures import ProcessPoolExecutor
from itertools import pairwise
from multiprocessing import get_context

from tools import lantern_latch_pulse_gap_band as core
from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_density as density
from . import lantern_latch_pulse_gap_spread as spread

ref, base, rhythm = density.ref, density.base, density.rhythm
MAIN, EXTRA, YEARS = density.MAIN, density.EXTRA, density.YEARS
STEM = ref.field.STEM + "-band"
PLAN = ref.source.ROOT / "research" / f"{STEM}-plan.ko.md"
FILE = ref.source.ROOT / "results/measured" / f"{STEM}.json"
PLAN_SHA = "b82293def7a1bb6f62816102a90b7e28b622d9b9e3b4e90ab678cfc8d92dfc98"
PIN = "ee4b83f7781eb1f949ced2bc11c66be4b9f391393f01ae03ba4b276065d77fbc"
CREDIT = density.CREDIT | {
    "changes": "Public threshold range simulation with fixed and heterogeneous private limits. One receiver per catalog, no real delivery."
}
RANGES = {"point": (20, 20), "band": (18, 22), "wide": (8, 32)}
SIZES = (100, 500)
AUDIENCES = ("one", "dispersed", "all", "varied")
COUNTS = (
    "stations",
    "catalogs",
    "watched",
    "weeks",
    "episodes",
    "out_of_band",
    "not_signaled",
)


def blank(tag):
    topics = ("full", "wide") if tag == "varied" else ("full", *RANGES)
    keys = (
        *core.fit.GRIDS,
        *(
            name + "_" + s
            for name in topics
            for s in core.SETTINGS
            if s != "previous" or name == "full"
        ),
    )
    return {
        "counts": dict.fromkeys(COUNTS, 0),
        "arms": {k: dict.fromkeys(core.FIELDS, 0) for k in keys},
    }


def add(row, counts, arms):
    require(arms.keys() == row["arms"].keys())
    for k, v in counts.items():
        row["counts"][k] += v
    for name, fields in arms.items():
        for k, v in fields.items():
            row["arms"][name][k] += v


def events(stations, week):
    edits = []
    for i, (times, prices) in enumerate(stations):
        path = rhythm.poll.years.events.week(
            times, prices, base.START + week * core.WEEK
        )
        edits.extend((t, i, b, a) for (_, b), (t, a) in pairwise(path))
    return sorted(edits)


def store(rows, stations):
    anchors = [prices[0] for _, prices in stations]
    n = len(anchors)
    require(min(anchors) > 32)
    common = [p - 20 for p in anchors]
    varied = [p - 10 - i % 21 for i, p in enumerate(anchors)]
    chosen = spread.selection(n, 0)
    watchers = {
        "one": [common[0]] + [0] * (n - 1),
        "dispersed": [c if i in chosen else 0 for i, c in enumerate(common)],
        "all": common,
        "varied": varied,
    }
    bounds = {
        tag: [(a - hi, a - lo) for a in anchors] for tag, (lo, hi) in RANGES.items()
    }
    for tag, caps in watchers.items():
        c = rows[tag]["counts"]
        c["stations"] += n
        c["catalogs"] += 1
        c["watched"] += sum(bool(v) for v in caps)
        c["out_of_band"] += sum(
            bool(v) and not low <= v <= high
            for v, (low, high) in zip(caps, bounds["band"], strict=True)
        )
    for w in range(4, 24):
        edits = events(stations, w)
        drops = [e for e in edits if e[2] > e[3]]
        public = {"full": drops} | {
            k: core.publish(drops, b) for k, b in bounds.items()
        }
        for tag, caps in watchers.items():
            chosen_feeds = (
                public if tag != "varied" else {k: public[k] for k in ("full", "wide")}
            )
            count, arms = core.compare(edits, caps, chosen_feeds)
            gap = count - sum(hit for _, hit in core.pairs(public["band"], caps))
            add(rows[tag], {"episodes": count, "weeks": 1, "not_signaled": gap}, arms)


def panel(year):
    support = dict.fromkeys(ref.field.SUPPORT, 0)
    stations = []
    for times, raw in ref.field.histories(year, YEARS[year], support):
        stations.append(
            (times, rhythm.holdout.normalize(raw) if int(year) <= 2021 else raw)
        )
    require(len(stations) == support["selected"])
    scores = {}
    for n in SIZES:
        rows = {tag: blank(tag) for tag in AUDIENCES}
        for i in range(0, len(stations), n):
            store(rows, stations[i : i + n])
        scores[str(n)] = rows
    return scores


def totals(data, size=100, tag="all", selected=MAIN):
    into = blank(tag)
    for year in selected:
        r = data["panels"][year][str(size)][tag]
        add(into, r["counts"], r["arms"])
    arms = into["arms"]
    for row in arms.values():
        for k in core.fit.GRIDS:
            target = arms[k]
            ok = (
                target["within3h"] > 0
                and row["paired_" + k] * 100 >= target["within3h"] * 95
            )
            for m in (10, 100):
                row[f"{k}_{m}x"] = ok and row["operations"] * m <= target["requests"]
    return into["counts"] | {"arms": arms}


def validate(row, tag, prior):
    c, a = row["counts"], row["arms"]
    base.counts(c, COUNTS)
    require(set(row) == {"counts", "arms"} and a.keys() == blank(tag)["arms"].keys())
    for k in ("stations", "weeks", "catalogs", "watched"):
        require(c[k] == prior["counts"][k])
    require(c["out_of_band"] <= c["watched"] and c["not_signaled"] <= c["episodes"])
    if tag != "varied":
        require(c["episodes"] == prior["counts"]["episodes"])
        require(not c["out_of_band"] and not c["not_signaled"])
        for name, label in (
            ("hourly", "hourly"),
            ("three", "three_hour"),
            ("full_previous", "public"),
        ):
            old = prior["arms"][label]
            arm = a[name]
            require(
                all(
                    old[k] == arm[k]
                    for k in ("sent", "requests", "frames", "within3h", "skipped")
                )
            )
            require(
                arm["paired_hourly"] == old["both_within3h"]
                and arm["within3h"] + arm["late"] == old["found"]
            )
    for name, r in a.items():
        base.counts(r, core.FIELDS)
        require(r["operations"] == r["requests"] + r["sent"])
        require(r["within3h"] + r["late"] + r["missed"] == c["episodes"])
        for k in core.fit.GRIDS:
            both = r["paired_" + k]
            require(both <= min(r["within3h"], a[k]["within3h"]))
            require(r["within3h"] + a[k]["within3h"] - both <= c["episodes"])
        if name in core.fit.GRIDS:
            require(
                r["requests"] == len(core.fit.GRIDS[name]) * c["weeks"]
                and not (r["frames"] or r["sent"] or r["skipped"])
            )
            require(r["paired_" + name] == r["within3h"])
        else:
            ch, mode = name.split("_")
            require(c["episodes"] <= r["frames"] <= prior["counts"]["all_frames"])
            require(
                c["weeks"] <= r["requests"] <= (core.SETTINGS[mode][2] + 1) * c["weeks"]
            )
            require(
                r["requests"] - c["weeks"] + r["skipped"] <= r["sent"] <= r["frames"]
            )
            require(r["frames"] == a[ch + "_instant"]["frames"])
            if mode in ("limited", "late"):
                require(r["sent"] == a[ch + "_long"]["sent"])
            if ch == "full":
                require(r["frames"] == prior["counts"]["all_frames"])
    if tag != "varied":
        require(
            a["point_long"]["frames"]
            <= a["band_long"]["frames"]
            <= a["wide_long"]["frames"]
        )


def check(doc):
    require(doc.keys() == {"plan", "reference", "credit", "panels"})
    require(doc["plan"] == PLAN_SHA == hashlib.sha256(PLAN.read_bytes()).hexdigest())
    require(doc["credit"] == CREDIT and doc["reference"] == [density.PIN, spread.PIN])
    require(doc["panels"].keys() == YEARS.keys())
    old, dispersed = density.read()["panels"], spread.read()["panels"]
    for y, panels in doc["panels"].items():
        require(set(panels) == set(map(str, SIZES)))
        for size, rows in panels.items():
            require(set(rows) == set(AUDIENCES))
            for tag, row in rows.items():
                prior = (
                    dispersed[y][size]["0"]
                    if tag == "dispersed"
                    else old[y][size]["all" if tag == "varied" else tag]
                )
                validate(row, tag, prior)
                for name, a in row["arms"].items():
                    require(
                        all(
                            a[k] == rows["all"]["arms"][name][k]
                            for k in ("sent", "frames")
                        )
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
            "reference": [density.PIN, spread.PIN],
            "credit": CREDIT,
            "panels": panels,
        }
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    g = p.add_mutually_exclusive_group()
    g.add_argument("--measure", action="store_true")
    g.add_argument("--replay", action="store_true")
    args = p.parse_args()
    if args.measure:
        data = measure()
        with FILE.open("xb") as out:
            out.write(base.canonical(data))
        print(hashlib.sha256(FILE.read_bytes()).hexdigest())
    else:
        data = read()
        if args.replay:
            require(data == measure())
    for size in SIZES:
        print(size, totals(data, size)["arms"]["band_long"])
