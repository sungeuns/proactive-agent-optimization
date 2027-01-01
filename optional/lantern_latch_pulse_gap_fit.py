"""A one-device opt-in decision at a fixed publication delay, replayed week by week."""

import argparse
import hashlib
import json
from collections import deque
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context

from tools import lantern_latch_pulse_gap_fit as fit
from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_allowance_device as csv
from . import lantern_latch_pulse_gap_packet as packet

ref, base = packet.ref, packet.base
STEM = ref.field.STEM + "-fit"
PLAN = ref.source.ROOT / "research" / f"{STEM}-plan.ko.md"
FILE = ref.source.ROOT / "results/measured" / f"{STEM}.json"
PLAN_SHA = "532937262b5087a82a95055b6361c595402fb03858e50fc603876c29a633303f"
PIN = "8b7a0e885c433f41b190cdc4cfde622e79255d70c0bdf5936fe76049332c8ec4"
CREDIT = packet.CREDIT | {
    "changes": "Simulated private decisions for fixed 60-minute publication on French diesel histories. No real subscriptions, prices for sale, or deliveries."
}
DELAYS = (0, 10, 60)
ARMS = (*fit.ARMS, "selected", "quiet_alternative")
COUNTS = ("weeks", "episodes", "signals", "starts", "stops", "csv_checks")


def blank():
    return dict.fromkeys(COUNTS, 0) | {
        "training": dict.fromkeys(fit.REASONS, 0),
        "on_trial": dict.fromkeys(fit.REASONS, 0),
        "arms": {name: dict.fromkeys(fit.FIELDS, 0) for name in ARMS},
    }


def add(row, decision, observed, previous):
    on = decision["selected"] == "m60"
    row["training"][decision["reason"]] += 1
    if on:
        row["on_trial"][fit.reason(observed)] += 1
    row["starts"] += on and not previous
    row["stops"] += previous and not on
    row["weeks"] += 1
    for key in ("episodes", "signals"):
        row[key] += observed[key]
    for name, totals in row["arms"].items():
        values = observed["arms"][decision.get(name, name)]
        for field in fit.FIELDS:
            totals[field] += values[field]
    return on


def batch(rows, stations, year, first=False, observer=None):
    caps = [values[0] - 20 for _, values in stations]
    history = {d: deque(maxlen=4) for d in DELAYS}
    previous = dict.fromkeys(DELAYS, False)
    for w in range(24):
        if w >= 4:
            decisions = {d: fit.decide(history[d]) for d in DELAYS}
        changes = [
            packet.trigger.receive(raw, caps)
            for raw in packet.trigger.messages(stations, w)
        ]
        _, entries = packet.rhythm.observations(stations, w)
        spans = [(start, end) for start, end, *_ in entries]
        for d in DELAYS:
            row = rows[str(d)]
            observed = fit.week(changes, spans, d * 60)
            if w >= 4:
                decision = decisions[d]
                previous[d] = add(row, decision, observed, previous[d])
                if observer is not None:
                    observer(d, decision, observed, changes, spans)
                if first and not d:
                    actual = fit.fit(*csv.inputs(stations, year, w))
                    require(
                        all(actual[key] == value for key, value in decision.items())
                    )
                    require(actual["evaluation"] == observed)
                    row["csv_checks"] += 1
            history[d].append(observed)


def panel(year, observer=None):
    rows = {str(d): blank() for d in DELAYS}
    group = []
    first = True
    for times, raw in ref.field.histories(
        year, ref.YEARS[year], dict.fromkeys(ref.field.SUPPORT, 0)
    ):
        values = ref.rhythm.holdout.normalize(raw) if int(year) <= 2021 else raw
        group.append((times, values))
        if len(group) == 20:
            batch(rows, group, year, first, observer)
            group = []
            first = False
    if group:
        batch(rows, group, year, observer=observer)
    return rows


def totals(doc, delay=0, selected=ref.MAIN):
    rows = [doc["panels"][y][str(delay)] for y in selected]

    def aggregate(template, parts):
        if type(template) is int:
            return sum(parts)
        return {
            k: aggregate(v, [part[k] for part in parts]) for k, v in template.items()
        }

    return aggregate(blank(), rows)


def check(doc):
    require(set(doc) == {"credit", "plan", "reference", "panels"})
    require(doc["plan"] == PLAN_SHA == hashlib.sha256(PLAN.read_bytes()).hexdigest())
    require(doc["credit"] == CREDIT and doc["reference"] == packet.PIN)
    require(doc["panels"].keys() == ref.YEARS.keys())
    prior, earlier = packet.read(), ref.read()
    for year, rows in doc["panels"].items():
        require(set(rows) == {str(d) for d in DELAYS})
        raw = prior["panels"][year]
        reference = ref.totals(earlier, selected=(year,))
        for key, r in rows.items():
            require(r.keys() == blank().keys() and r["arms"].keys() == set(ARMS))
            base.counts({k: r[k] for k in COUNTS}, COUNTS)
            require(
                r["episodes"] == reference["episodes"]
                and r["weeks"] == reference["weeks"]
            )
            require(
                r["signals"] == reference["sent"]
                and r["csv_checks"] == (20 if key == "0" else 0)
            )
            for label in ("training", "on_trial"):
                base.counts(r[label], fit.REASONS)
            require(sum(r["training"].values()) == r["weeks"])
            require(sum(r["on_trial"].values()) == r["training"]["pilot"])
            require(
                0 <= r["starts"] - r["stops"] <= reference["catalogs"]
                and r["starts"] <= r["training"]["pilot"]
            )
            h = r["arms"]["hourly"]["within3h"]
            for name, row in r["arms"].items():
                base.counts(row, fit.FIELDS)
                require(row["operations"] == row["requests"] + row["sent"])
                require(row["within3h"] + row["late"] + row["missed"] == r["episodes"])
                for compare in fit.BASES:
                    pair = row["paired_" + compare]
                    anchor = r["arms"][compare]["within3h"]
                    require(pair <= min(row["within3h"], anchor))
                    require(row["within3h"] + anchor - pair <= r["episodes"])
                if name in fit.ARMS:
                    if name in fit.BASES:
                        target = raw["hours_1" if name == "hourly" else "hours_3"]
                    else:
                        target = raw[packet.name(int(name[1:]), int(key), False)]
                    require(
                        all(
                            row[k] == target[k]
                            for k in ("requests", "sent", "within3h")
                        )
                    )
                    require(row["paired_hourly"] == target["both_within3h"])
                    require(row["within3h"] + row["late"] == target["found"])
            on = r["arms"]["selected"]
            quiet = r["arms"]["quiet_alternative"]
            require(on["sent"] == quiet["sent"] <= r["arms"]["m60"]["sent"])
            require(on["requests"] - quiet["requests"] == 112 * r["training"]["empty"])
            require(on["paired_hourly"] >= r["arms"]["m60"]["paired_hourly"])
            require(h == r["arms"]["hourly"]["paired_hourly"])
    return doc


def measure():
    with ProcessPoolExecutor(4, mp_context=get_context("spawn")) as pool:
        panels = dict(zip(ref.YEARS, pool.map(panel, ref.YEARS), strict=True))
    return check(
        {"plan": PLAN_SHA, "credit": CREDIT, "reference": packet.PIN, "panels": panels}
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
        with FILE.open("xb") as f:
            f.write(base.canonical(data))
        print(hashlib.sha256(FILE.read_bytes()).hexdigest())
    else:
        data = read()
        if args.replay:
            require(measure() == data)
    for selected in (ref.MAIN, ref.EXTRA):
        summary = totals(data, selected=selected)
        print(summary["training"], summary["on_trial"], summary["arms"]["selected"])
