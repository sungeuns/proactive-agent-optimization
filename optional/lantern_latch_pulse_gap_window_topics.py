"""Anonymous counts for static topic widths. All dates and totals are proxies."""

import argparse
import hashlib
import json
from bisect import bisect_left
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context

from tools import lantern_latch_pulse_gap_window_topics as engine
from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_window_wait as prior

STEM = prior.ref.field.STEM + "-window-topics"
PLAN = prior.ref.source.ROOT / "research" / f"{STEM}-plan.ko.md"
FILE = prior.ref.source.ROOT / "results" / "measured" / f"{STEM}.json"
PLAN_SHA = "d3d44cc66ae1da5cd8a5bbf6a92f0b20f528bb67e6180351074c3f7122ca6c0b"
PIN = "a0bb70f8cb888c5eaef86f8e31b05c550f7eb9ae4e5fe2ae326d16f573177aec"
CREDIT = prior.CREDIT | {
    "changes": "Derived anonymous counts for one interested agent per fuel-price series. No real subscriptions, orders or messages."
}
YEARS = prior.YEARS
WIDTHS = engine.MINIMUMS
PUBLIC = (
    "weeks",
    "item_weeks",
    "active",
    "publications",
    "items",
    "edits",
    "segments",
    "comparisons",
    "target",
    "strict",
    "episodes",
    "useful",
    "eligible",
    "no_longer_active",
)
PART = (
    "deliveries",
    "active_deliveries",
    "filtered",
    "undersized",
    "exposed",
    "active_items",
)
HOURLY = prior.prior.core.fit.GRIDS["hourly"]
THREE = prior.prior.core.fit.GRIDS["three"]


def empty():
    return dict.fromkeys(PUBLIC, 0) | {
        "widths": {str(k): dict.fromkeys(PART, 0) for k in WIDTHS}
    }


def oracle(evidence, cap):
    entry = None
    for at, b, a in evidence:
        if a > cap:
            entry = None
        elif b > cap:
            entry = at
    return entry


def week(row, edits, anchors):
    n = len(anchors)
    bounds = [(a - 22, a - 18) for a in anchors]
    caps = [a - 20 for a in anchors]
    paths, spans, reads, _ = prior.grid.inputs(edits, bounds, caps)
    target = {(spans[k][0], spans[k][1]): spans[k][2] for k in reads["hourly"]}
    active = {i for i, _ in target}
    row["weeks"] += 1
    row["item_weeks"] += n
    row["target"] += len(target)
    row["active"] += len(active)
    row["episodes"] += len(spans)
    packets = prior.batches(
        prior.prior.core.publish(edits, bounds), paths, spans, caps, 45
    )
    arrivals = []
    matched = set()
    raw = [(t * 1000, i, b, a) for t, i, b, a in edits]
    for (published, items), (at, length, available) in zip(
        engine.publications(raw, bounds), packets, strict=True
    ):
        require(published == at and len(items) == length)
        arrivals.append([item[0] for item in items])
        row["publications"] += 1
        row["items"] += length
        found = {}
        for i, total, firm, segments, evidence in items:
            row["edits"] += len(evidence)
            row["segments"] += len(segments)
            row["no_longer_active"] += not segments
            lo, hi = bounds[i]
            for cap in range(lo, hi + 1):
                row["comparisons"] += 1
                require(engine.match(segments, cap) == oracle(evidence, cap))
            entry = engine.match(segments, caps[i])
            if entry is None:
                continue
            key = (i, (entry - engine.LAG) // 1000)
            require(key not in matched)
            matched.add(key)
            found[key] = (total, firm)
            row["useful"] += 1
            request = published + 1000
            if request + 3630 >= firm:
                continue
            require(total == prior.prior.quote(paths[i], request)[0] <= caps[i])
            row["eligible"] += 1
            if (
                key in target
                and request < 1000 * target[key]
                and request <= 1000 * (key[1] + 10800)
            ):
                row["strict"] += 1
        require(found == {spans[k][:2]: v for k, v in available.items()})
    public = prior.prior.core.publish(edits, bounds)
    for width in WIDTHS:
        group = engine.groups(n, width)
        sizes = Counter(group)
        live = Counter(group[i] for i in active)
        dest = row["widths"][str(width)]
        dest["undersized"] += n if n < width else 0
        dest["exposed"] += sum(k * k for k in sizes.values())
        buckets = {(group[i], bisect_left(HOURLY, t)) for t, i, _, _ in public}
        dest["filtered"] += sum(
            sizes[g] for g, slot in buckets if slot < len(HOURLY) - 1
        )
        for indices in arrivals:
            relevant = {group[i] for i in indices}
            dest["deliveries"] += sum(sizes[g] for g in relevant)
            dest["active_deliveries"] += sum(live[g] for g in relevant)
            dest["active_items"] += sum(i in active for i in indices)


def panel(year):
    ref = prior.ref
    support = dict.fromkeys(ref.field.SUPPORT, 0)
    series = [
        (
            ts,
            prior.grid.band.rhythm.holdout.normalize(raw) if int(year) <= 2021 else raw,
        )
        for ts, raw in ref.field.histories(year, YEARS[year], support)
    ]
    require(len(series) == support["selected"])
    row = empty()
    for start in range(0, len(series), 100):
        part = series[start : start + 100]
        anchors = [p[0] for _, p in part]
        for w in range(4, 24):
            week(row, prior.grid.band.events(part, w), anchors)
    return row


def totals(doc, selected=YEARS):
    r = empty()
    for year in selected:
        prior.add(r, doc["panels"][year])
    h = (r["weeks"] + r["item_weeks"]) * len(HOURLY)
    three = (r["weeks"] + r["item_weeks"]) * len(THREE)
    source = r["weeks"] + r["publications"]
    active = r["active"] * len(HOURLY)
    for d in r["widths"].values():
        devices = d["deliveries"] + r["item_weeks"]
        full = source + devices
        d.update(
            devices=devices,
            full=full,
            with_origin=full + r["publications"],
            selective=r["weeks"] * len(HOURLY) + d["filtered"] + r["item_weeks"],
            busy=d["active_deliveries"] + r["active"],
        )
        for factor in (10, 100):
            d[f"hourly_{factor}x"] = (
                r["target"] > 0
                and r["strict"] * 100 >= 95 * r["target"]
                and full * factor <= h
            )
    return r | {"hourly": h, "three": three, "source": source, "busy_hourly": active}


def check(doc):
    require(set(doc) == {"plan", "credit", "reference", "panels"})
    require(doc["plan"] == PLAN_SHA == hashlib.sha256(PLAN.read_bytes()).hexdigest())
    require(
        doc["credit"] == CREDIT
        and doc["reference"] == prior.PIN
        and doc["panels"].keys() == YEARS.keys()
    )
    original = prior.read()
    for year, r in doc["panels"].items():
        prior.add(empty(), r)
        old = original["panels"][year]["100"]
        a = old["waits"]["45"]
        require(
            r["weeks"] == old["weeks"]
            and r["target"] == old["target"]
            and r["episodes"] == old["episodes"]
        )
        require(
            r["publications"] == a["sent"]
            and r["items"] == a["items"]
            and r["useful"] == a["useful"]
        )
        require(r["comparisons"] == 5 * r["items"] and r["segments"] <= r["edits"])
        require(
            r["strict"] <= min(r["eligible"], r["target"])
            and r["eligible"] <= r["useful"] <= r["items"] - r["no_longer_active"]
        )
        require(r["active"] <= r["item_weeks"] and r["active"] <= r["target"])
        top = r["widths"]["100"]
        for key, d in r["widths"].items():
            require(r["items"] <= d["deliveries"] <= top["deliveries"])
            require(
                d["active_items"] == top["active_items"] <= r["items"]
                and d["active_items"] <= d["active_deliveries"] <= d["deliveries"]
            )
            require(d["undersized"] <= d["exposed"] <= r["item_weeks"] * 100)
            require(
                d["exposed"]
                >= int(key) * (r["item_weeks"] - d["undersized"]) + d["undersized"]
            )
            require(d["filtered"] <= (len(HOURLY) - 1) * r["item_weeks"])
        one = r["widths"]["1"]
        require(
            one["deliveries"] == r["items"]
            and one["exposed"] == r["item_weeks"]
            and not one["undersized"]
        )
    return doc


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    require(hashlib.sha256(raw).hexdigest() == PIN and prior.base.canonical(doc) == raw)
    return check(doc)


def measure():
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == PLAN_SHA)
    with ProcessPoolExecutor(3, mp_context=get_context("spawn")) as pool:
        data = dict(zip(YEARS, pool.map(panel, YEARS), strict=True))
    return check(
        {"credit": CREDIT, "plan": PLAN_SHA, "reference": prior.PIN, "panels": data}
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--measure", action="store_true")
    group.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.measure:
        doc = measure()
        payload = prior.base.canonical(doc)
        with FILE.open("xb") as out:
            out.write(payload)
        print(hashlib.sha256(payload).hexdigest())
    else:
        doc = read()
        if args.replay:
            require(doc == measure())
    result = totals(doc)
    print(result["target"], result["strict"], result["hourly"], result["widths"]["10"])
