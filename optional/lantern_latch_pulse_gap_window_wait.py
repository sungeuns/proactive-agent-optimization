"""Annual comparison of fixed public waits. Candidate selection used 2018."""

import argparse
import hashlib
import json
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context

from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_window_packet as prior

grid, base, ref = prior.grid, prior.base, prior.ref
MAIN, EXTRA, YEARS, SIZES, WEEK = (
    prior.MAIN,
    prior.EXTRA,
    prior.YEARS,
    prior.SIZES,
    prior.WEEK,
)
STEM = ref.field.STEM + "-window-wait"
PLAN = ref.source.ROOT / "research" / f"{STEM}-plan.ko.md"
FILE = ref.source.ROOT / "results/measured" / f"{STEM}.json"
PLAN_SHA = "97a3aadf6130ce04df205ccc17ed1c531d1c48bc288fe15e637fcbc006325e94"
PIN = "c7bf27bb574ead9e54cece7eafc6b63196dd7153dd6d6416926c61f05fdaee46"
CREDIT = prior.CREDIT | {
    "changes": "Fixed public wait comparisons on French diesel observations. Post hoc candidate selection on 2018. No real alerts."
}
WAITS = (20, 45, 60, 90, 120, 150)
COUNTS = ("weeks", "episodes", "target", "hourly_reads")
PACKET = ("sent", "items", "useful")
FIELDS = (*PACKET, *prior.FIELDS)


def blank():
    return dict.fromkeys(COUNTS, 0) | {
        "waits": {str(w): dict.fromkeys(FIELDS, 0) for w in WAITS}
    }


def batches(public, paths, spans, caps, wait):
    """All private crossings are public here because every cap is in-band."""
    frames = []
    for t, i, b, a in public:
        if t + 5 > WEEK:
            break
        if not frames or t + 5 > frames[-1][0]:
            frames.append((min(t + 5 + wait * 60, WEEK), {}))
        # Public schedule and item count are independent of the private cap.
        frames[-1][1].setdefault(i, []).append((t, b, a))
    origins = {(i, s): k for k, (i, s, _) in enumerate(spans)}
    packets = []
    for at, items in frames:
        matches = {}
        for i, changes in items.items():
            # The delivered journal includes intervening price increases.
            # The quote only uses edits already submitted at publication.
            quote = prior.quote(paths[i], at * 1000)
            if quote[0] > caps[i]:
                continue
            for t, b, a in reversed(changes):
                if b > caps[i] >= a:
                    matches[origins[i, t]] = quote
                    break
        packets.append((at * 1000, len(items), matches))
    return packets


def week(row, edits, bounds, caps):
    require(all(lo <= cap <= hi for (lo, hi), cap in zip(bounds, caps, strict=True)))
    paths, spans, reads, meta = grid.inputs(edits, bounds, caps)
    target = reads["hourly"]
    public = prior.core.publish(edits, bounds)
    row["weeks"] += 1
    row["target"] += len(target)
    row["episodes"] += len(spans)
    row["hourly_reads"] += meta["hourly"]["requests"]
    for wait in WAITS:
        packets = batches(public, paths, spans, caps, wait)
        if wait == 150:
            require(packets == prior.batches(edits, bounds, paths, spans, caps))
        result = prior.simulate(paths, spans, target, packets, 500, False)
        out = row["waits"][str(wait)]
        out["sent"] += len(packets)
        out["items"] += sum(n for _, n, _ in packets)
        out["useful"] += sum(len(ids) for _, _, ids in packets)
        for k, v in result.items():
            out[k] += v


def panel(year):
    support = dict.fromkeys(ref.field.SUPPORT, 0)
    items = [
        (ts, grid.band.rhythm.holdout.normalize(raw) if int(year) <= 2021 else raw)
        for ts, raw in ref.field.histories(year, YEARS[year], support)
    ]
    require(len(items) == support["selected"])
    result = {}
    for size in SIZES:
        row = result[str(size)] = blank()
        for i in range(0, len(items), size):
            group = items[i : i + size]
            anchors = [values[0] for _, values in group]
            caps = [a - 20 for a in anchors]
            bounds = [(a - 22, a - 18) for a in anchors]
            for w in range(4, 24):
                week(row, grid.band.events(group, w), bounds, caps)
    return result


def add(target, row):
    require(type(row) is dict and row.keys() == target.keys())
    for key, x in row.items():
        if type(target[key]) is dict:
            add(target[key], x)
        else:
            require(type(x) is int and x >= 0)
            target[key] += x


def totals(doc, size=100, selected=MAIN):
    row = blank()
    for year in selected:
        add(row, doc["panels"][year][str(size)])
    for a in row["waits"].values():
        ok = row["target"] > 0 and a["strict"] * 100 >= row["target"] * 95
        a["hourly_95"] = ok
        for n in (10, 100):
            for metric in ("operations", "with_origin"):
                a[f"{metric}_{n}x"] = ok and n * a[metric] <= row["hourly_reads"]
    return row


def settings(doc, size=100, metric="operations", factor=10):
    require(
        size in SIZES
        and metric in ("operations", "with_origin")
        and factor in (10, 100)
    )
    annual = {y: totals(doc, size, (y,))["waits"] for y in YEARS}
    overall = totals(doc, size, YEARS)["waits"]
    eligible = [
        w
        for w in WAITS
        if all(rows[str(w)][f"{metric}_{factor}x"] for rows in annual.values())
    ]
    return {
        "passing": eligible,
        "shortest": min(eligible, default=None),
        "cheapest": min(
            eligible, key=lambda w: (overall[str(w)][metric], w), default=None
        ),
    }


def check(doc):
    require(set(doc) == {"plan", "credit", "reference", "panels"})
    require(doc["plan"] == PLAN_SHA == hashlib.sha256(PLAN.read_bytes()).hexdigest())
    require(
        doc["credit"] == CREDIT
        and doc["reference"] == prior.PIN
        and doc["panels"].keys() == YEARS.keys()
    )
    old = prior.read()
    for year, panels in doc["panels"].items():
        require(set(panels) == set(map(str, SIZES)))
        for key, row in panels.items():
            control = old["panels"][year][key]
            add(blank(), row)
            require(all(row[k] == control[k] for k in COUNTS))
            fixed = row["waits"]["150"]
            require(all(fixed[k] == control[k] for k in PACKET))
            require(
                all(
                    fixed[k] == control["delays"]["500"]["packet"][k]
                    for k in prior.FIELDS
                )
            )
            previous = None
            for wait in WAITS:
                r = row["waits"][str(wait)]
                require(
                    r["sent"] <= r["items"]
                    and r["useful"] <= min(row["episodes"], r["items"])
                )
                require(previous is None or r["sent"] <= previous)
                previous = r["sent"]
                require(row["weeks"] <= r["requests"] <= row["weeks"] * 57)
                require(r["requests"] + r["skipped"] <= r["sent"] + row["weeks"])
                require(
                    r["strict"]
                    <= r["paired"]
                    <= r["timely"]
                    <= r["local"] + r["fresh"]
                    <= row["episodes"]
                )
                require(r["paired"] <= row["target"] and r["local"] <= r["useful"])
                require(
                    r["operations"] == r["requests"] + r["sent"]
                    and r["with_origin"] == r["operations"] + r["sent"]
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
    for size in SIZES:
        for key in ("operations", "with_origin"):
            print(size, key, settings(doc, size, key))
