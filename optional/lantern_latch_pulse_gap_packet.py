"""Pack all price drops on the public side before any private threshold tests."""

import argparse
import hashlib
import json
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context

from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_coalesce as ref

trigger, rhythm, base = ref.trigger, ref.rhythm, ref.base
STEM = ref.field.STEM + "-packet"
PLAN = ref.source.ROOT / "research" / f"{STEM}-plan.ko.md"
FILE = ref.source.ROOT / "results/measured" / f"{STEM}.json"
PLAN_SHA = "25b39b0b59c9e4cc9a024902f34b401c7bfd5582b9150f11e3c113e3b3c1499b"
PIN = "9e0a69aed024f0f7258b4e59109296504789d6c1adbd792182d691c9fae15b1f"
CREDIT = ref.CREDIT | {
    "changes": "Simulated seller-side bundles of all observed French diesel drops with a local threshold. No real messages or end-user alerts."
}
WINDOWS = (0, 15, 60, 120)
FIELDS = (*ref.FIELDS, "frames", "sent", "received", "bytes")
PERIODIC = {
    f"hours_{k}": tuple(range(1800, ref.WEEK, 3600 * k)) + (ref.WEEK,)
    for k in (1, 2, 3)
}


def name(window, delay, lost):
    return f"w{window}_d{delay}" + ("_lost" if lost else "")


def blank():
    return {
        key: dict.fromkeys(FIELDS, 0)
        for key in (
            *PERIODIC,
            *(name(w, d // 60, lost) for w in WINDOWS for d, lost in ref.CHANNELS),
        )
    }


def pack(frames, window):
    """One bounded timer per public catalog. The publisher does not see caps."""
    body = bytearray()
    last = deadline = 0
    for frame in frames:
        t = int.from_bytes(frame[2:6])
        require(len(frame) == 16 and 1 <= t <= ref.WEEK and t >= last)
        last = t
        if body and t > deadline:
            yield deadline, bytes(body)
            body.clear()
        if not body:
            deadline = min(t + window * 60, ref.WEEK)
        body.extend(frame)
    if body:
        yield deadline, bytes(body)


def read_bundles(frames, window, caps):
    """Check every frame, even after an eligible event in the same bundle."""
    for at, body in pack(frames, window):
        crossing = False
        for i in range(0, len(body), 16):
            issued, match = trigger.receive(body[i : i + 16], caps)
            require(at - window * 60 <= issued <= at)
            crossing |= match
        yield at, len(body), crossing


def score(row, episodes, visits, hourly):
    found, seen = ref.seen(episodes, visits)
    row["requests"] += len(visits)
    row["found"] += found
    row["within3h"] += len(seen)
    row["both_within3h"] += len(hourly & seen)


def batch(rows, stations):
    caps = [values[0] - 20 for _, values in stations]
    for week in range(4, 24):
        _, episodes = rhythm.observations(stations, week)
        _, hourly = ref.seen(episodes, trigger.HOURLY)
        for key, visits in PERIODIC.items():
            score(rows[key], episodes, visits, hourly)
        frames = list(trigger.messages(stations, week))
        for window in WINDOWS:
            bundles = list(read_bundles(frames, window, caps))
            size = sum(n for _, n, _ in bundles)
            require(size == len(frames) * 16)
            for delay, lost in ref.CHANNELS:
                row = rows[name(window, delay // 60, lost)]
                row["frames"] += len(frames)
                row["bytes"] += size
                row["sent"] += len(bundles)
                selected = []
                for at, _, valid in bundles:
                    arrives = at + delay
                    if lost and (week * 7 + arrives // ref.DAY) % 5 == 2:
                        continue
                    row["received"] += 1
                    if valid and arrives < ref.WEEK and len(selected) < 14:
                        selected.append(arrives)
                score(row, episodes, [*selected, ref.WEEK], hourly)


def panel(year):
    support = dict.fromkeys(ref.field.SUPPORT, 0)
    rows = blank()
    group = []
    for times, raw in ref.field.histories(year, ref.YEARS[year], support):
        values = rhythm.holdout.normalize(raw) if int(year) <= 2021 else raw
        group.append((times, values))
        if len(group) == 20:
            batch(rows, group)
            group = []
    if group:
        batch(rows, group)
    return rows


def totals(doc, selected=ref.MAIN):
    panels = [doc["panels"][year] for year in selected]
    return {key: {k: sum(p[key][k] for p in panels) for k in FIELDS} for key in blank()}


def check(doc):
    require(set(doc) == {"plan", "reference", "credit", "panels"})
    require(doc["plan"] == PLAN_SHA == hashlib.sha256(PLAN.read_bytes()).hexdigest())
    require(doc["reference"] == ref.PIN and doc["credit"] == CREDIT)
    require(doc["panels"].keys() == ref.YEARS.keys())
    prior = ref.read()
    for year, rows in doc["panels"].items():
        require(rows.keys() == blank().keys())
        earlier = ref.totals(prior, selected=(year,))
        weeks = earlier["weeks"]
        for key, r in rows.items():
            base.counts(r, FIELDS)
            require(
                r["both_within3h"] <= min(r["within3h"], earlier["hourly_within3h"])
            )
            require(r["within3h"] <= r["found"] <= earlier["episodes"])
            require(
                r["within3h"] + earlier["hourly_within3h"] - r["both_within3h"]
                <= earlier["episodes"]
            )
            if key in PERIODIC:
                require(r["requests"] == len(PERIODIC[key]) * weeks)
                require(not sum(r[k] for k in ("frames", "sent", "received", "bytes")))
            else:
                require(weeks <= r["requests"] <= 15 * weeks)
                require(r["received"] <= r["sent"] <= r["frames"] == earlier["sent"])
                require(r["bytes"] == 16 * r["frames"])
                require(r["sent"] == rows[key.split("_d")[0] + "_d0"]["sent"])
                if not key.endswith("_lost"):
                    require(r["sent"] == r["received"])
        require(rows["hours_1"]["both_within3h"] == earlier["hourly_within3h"])
        for delay, lost in ref.CHANNELS:
            a = ref.totals(prior, delay=delay // 60, outage=lost, selected=(year,))
            r = rows[name(0, delay // 60, lost)]
            require(all(r[k] == a[k] for k in ref.FIELDS))
    return doc


def compare_csv():
    """Check 40 real windows against the separate CLI implementation on replay."""
    from . import lantern_latch_pulse_gap_allowance_device as csv

    for year in ref.EXTRA:
        stations = csv.data.sample(year)
        rows = blank()
        batch(rows, stations)
        windows = [csv.inputs(stations, year, week) for week in range(4, 24)]
        for w in WINDOWS:
            for d in ref.MINUTES:
                reference = rows[name(w, d, False)]
                actuals = [
                    csv.trial.compare(*files, delay=d * 60, bundle=w * 60)
                    for files in windows
                ]
                require(sum(a["signals"] for a in actuals) == reference["frames"])
                require(sum(a["seller_batches"] for a in actuals) == reference["sent"])
                for field in ("requests", "within3h"):
                    require(
                        sum(a["arms"]["packet"][field] for a in actuals)
                        == reference[field]
                    )
                require(
                    sum(a["episodes"] - a["arms"]["packet"]["missed"] for a in actuals)
                    == reference["found"]
                )


def measure():
    with ProcessPoolExecutor(4, mp_context=get_context("spawn")) as pool:
        panels = dict(zip(ref.YEARS, pool.map(panel, ref.YEARS), strict=True))
    return check(
        {"reference": ref.PIN, "plan": PLAN_SHA, "credit": CREDIT, "panels": panels}
    )


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    require(hashlib.sha256(raw).hexdigest() == PIN and raw == base.canonical(doc))
    return check(doc)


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
            compare_csv()
    for selected in (ref.MAIN, ref.EXTRA):
        rows = totals(data, selected)
        for key in (*PERIODIC, *(name(w, 0, False) for w in WINDOWS)):
            print(key, rows[key])
