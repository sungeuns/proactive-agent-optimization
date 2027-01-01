"""Evaluate prospective choices only where a seller can pilot alternate intervals."""

import argparse
import hashlib
import json
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context

from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_fit as fixed

fit, base, ref = fixed.fit, fixed.base, fixed.ref
STEM = ref.field.STEM + "-options"
PLAN = ref.source.ROOT / "research" / f"{STEM}-plan.ko.md"
FILE = ref.source.ROOT / "results/measured" / f"{STEM}.json"
PLAN_SHA = "5fca04d0600c7357987812ff07878d033b0b9c4dfa8dcafc12d139198fdde62f"
PIN = "77d109eb75ac4c6a489c95ac81fad77ec2354347f93dff5456676a63f7ebb103"
POLICIES = ("option", "unknown")
FIELDS = (*fit.FIELDS, "both_fixed")


def blank():
    return {
        name: {
            "counts": dict.fromkeys(fit.ARMS, 0),
            "metrics": dict.fromkeys(FIELDS, 0),
        }
        for name in POLICIES
    }


def panel(year):
    data = {str(d): blank() for d in fixed.DELAYS}

    def add(delay, choice, observed, drops, spans):
        def timely(name):
            ticks = (
                fit.GRIDS[name]
                if name in fit.GRIDS
                else fit.schedule(drops, int(name[1:]), delay * 60)[0]
            )
            return ref.seen(spans, ticks)[1]

        original = timely("m60")
        for mode, row in data[str(delay)].items():
            name = choice["option"]
            if mode == "unknown" and choice["reason"] == "empty":
                training = choice["training"]["arms"]
                if training["m60"]["operations"] < training["three"]["operations"]:
                    name = "m60"
            row["counts"][name] += 1
            values = observed["arms"][name]
            for k in fit.FIELDS:
                row["metrics"][k] += values[k]
            seen = timely(name)
            require(len(seen) == values["within3h"])
            row["metrics"]["both_fixed"] += len(original & seen)

    require(fixed.panel(year, add) == fixed.read()["panels"][year])
    return data


def totals(doc, delay=0, selected=ref.MAIN):
    rows = [doc["panels"][year][str(delay)] for year in selected]
    summary = blank()
    for mode, policy in summary.items():
        for key, fields in policy.items():
            for field in fields:
                fields[field] = sum(r[mode][key][field] for r in rows)
    return summary


def check(doc):
    require(set(doc) == {"panels", "plan", "reference", "credit"})
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == PLAN_SHA == doc["plan"])
    require(doc["reference"] == fixed.PIN and doc["credit"] == fixed.CREDIT)
    prior = fixed.read()
    require(doc["panels"].keys() == ref.YEARS.keys())
    for year, panel in doc["panels"].items():
        require(panel.keys() == prior["panels"][year].keys())
        for delay, policies in panel.items():
            r = prior["panels"][year][delay]
            require(set(policies) == set(POLICIES))
            for name, p in policies.items():
                require(set(p) == {"counts", "metrics"})
                base.counts(p["counts"], fit.ARMS)
                require(sum(p["counts"].values()) == r["weeks"])
                if name == "option":
                    require(p["counts"]["three"] == r["training"]["empty"])
                else:
                    require(p["counts"]["three"] <= r["training"]["empty"])
                    for k in ("hourly", "m0", "m15", "m120"):
                        require(p["counts"][k] == policies["option"]["counts"][k])
                a = p["metrics"]
                base.counts(a, FIELDS)
                require(a["requests"] + a["sent"] == a["operations"])
                require(a["within3h"] + a["late"] + a["missed"] == r["episodes"])
                for anchor, metric in (
                    ("hourly", "paired_hourly"),
                    ("three", "paired_three"),
                    ("m60", "both_fixed"),
                ):
                    comparable = r["arms"][anchor]["within3h"]
                    require(a[metric] <= min(a["within3h"], comparable))
                    require(a["within3h"] + comparable - a[metric] <= r["episodes"])
    return doc


def measure():
    with ProcessPoolExecutor(4, mp_context=get_context("spawn")) as pool:
        panels = dict(zip(ref.YEARS, pool.map(panel, ref.YEARS), strict=True))
    return check(
        {
            "plan": PLAN_SHA,
            "credit": fixed.CREDIT,
            "reference": fixed.PIN,
            "panels": panels,
        }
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
    for years in (ref.MAIN, ref.EXTRA):
        print(totals(data, selected=years))
