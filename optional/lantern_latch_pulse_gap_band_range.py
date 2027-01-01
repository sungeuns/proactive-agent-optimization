"""Compare integer percentage points and the complete public interval in cents."""

import argparse
import json
import subprocess
from tempfile import TemporaryDirectory

from tools import lantern_latch_pulse_gap_band as core
from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_market_band as old

source, market, limit = old.source, old.market, old.limit
STEM = "lantern-latch-pulse-gap-band-range"
PLAN = source.ROOT / "research" / f"{STEM}-plan.ko.md"
FILE = source.ROOT / "results/measured" / f"{STEM}.json"
PLAN_SHA = "3f53573f6e4bed86058c96e9558ff4bc360f64d314ed102b5accbffcef4f072b"
PIN = "34fc628e63f47e95f8b60be760104d972b43927b1b945fff000143ed1b18dce1"
CREDIT = old.CREDIT | {
    "changes": "All cent thresholds between two rounded reference prices. Same registered 5 percent simulated private limits. No actual alerts."
}
FIELDS = ("frames", "sent", "discrete", "packets", "checks28", "checks56")
BANDS = {"band": (4, 6), "wide": (1, 10)}


def process(dest, group, refs):
    drops = sorted((t, i, a, b) for i, row in enumerate(group) for t, a, b in row[6])
    selected, _ = old.filter_drops(drops, refs)
    entries = sorted({s[1] for row in group for s in row[1]})
    caps = [row[5] for row in group]
    bucket = dest["eligible" if entries else "other" if drops else "silent"]
    for name, (low, high) in BANDS.items():
        rows = core.publish(drops, [core.range_pct(v, low, high) for v in refs])
        require(set(selected[name]) <= set(rows))
        packets = list(market.publish(rows, 0))
        arrivals = list(market.unpack(packets, caps))
        require([t for t, hit in arrivals if hit] == entries)
        r = bucket[name]
        r["frames"] += len(rows)
        r["sent"] += len(packets)
        r["discrete"] += len(selected[name])
        r["packets"] += len(list(market.publish(selected[name], 0)))
        for cap in old.CAPS:
            r["checks" + str(cap)] += len(limit.schedule(arrivals, 10, cap)[0])


def totals(doc, year="2014", cohort="active", topic="band", cap=28):
    require(
        topic in BANDS
        and cap in old.CAPS
        and year in old.YEARS
        and cohort in old.COHORTS
    )
    r = {
        k: sum(doc["panels"][year][p][topic][k] for p in old.COHORTS[cohort])
        for k in FIELDS
    }
    return r | {"operations": r["sent"] + r["checks" + str(cap)]}


def check(doc):
    require(
        set(doc) == {"plan", "credit", "reference", "panels"}
        and doc["plan"] == PLAN_SHA == source.digest(PLAN)
    )
    require(doc["reference"] == old.PIN and doc["credit"] == CREDIT)
    require(set(doc["panels"]) == set(old.YEARS))
    prev = old.read()
    for year, parts in doc["panels"].items():
        require(set(parts) == set(old.COHORTS["all"]))
        for key, values in parts.items():
            prior = prev["panels"][year][key]
            require(values.keys() == BANDS.keys())
            for name, row in values.items():
                require(
                    set(row) == set(FIELDS)
                    and all(type(n) is int and n >= 0 for n in row.values())
                )
                topic = prior["topics"][name]
                require(
                    topic["frames"]
                    == row["discrete"]
                    <= row["frames"]
                    <= prior["topics"]["all"]["frames"]
                )
                require(
                    topic["sent"]
                    == row["packets"]
                    <= row["sent"]
                    <= prior["topics"]["all"]["sent"]
                )
                require(row["sent"] - row["packets"] <= row["frames"] - row["discrete"])
                for cap in old.CAPS:
                    require(
                        row["checks" + str(cap)]
                        == prior["arms"][limit.name(0, 10, cap)]["requests"]
                    )
            require(all(values["band"][k] <= values["wide"][k] for k in FIELDS))
    return doc


def measure():
    require(source.digest(PLAN) == PLAN_SHA and source.digest(source.ZIP) == source.SHA)
    with TemporaryDirectory() as tmp:
        binary = old.compile_reducer(tmp)
        with subprocess.Popen(
            [
                "tar",
                "--use-compress-program=pigz",
                "-xOf",
                source.ZIP,
                *market.CREDIT["members"],
            ],
            stdout=subprocess.PIPE,
        ) as data:
            raw = subprocess.run(
                [binary], stdin=data.stdout, stdout=subprocess.PIPE, check=True
            )
            require(data.wait() == 0)
    panels = {}
    for year, text in zip(
        old.YEARS, raw.stdout.decode("ascii").split("NEXT\n"), strict=True
    ):
        dest = panels[year] = {
            k: {name: dict.fromkeys(FIELDS, 0) for name in BANDS}
            for k in old.COHORTS["all"]
        }
        for group, refs in old.parse(text, year):
            process(dest, group, refs)
    return check(
        {"plan": PLAN_SHA, "credit": CREDIT, "reference": old.PIN, "panels": panels}
    )


def read():
    require(source.digest(FILE) == PIN)
    doc = json.loads(FILE.read_bytes(), object_pairs_hook=unique)
    require(old.retail.canonical(doc) == FILE.read_bytes())
    return check(doc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    g = parser.add_mutually_exclusive_group()
    g.add_argument("--measure", action="store_true")
    g.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.measure:
        data = measure()
        with FILE.open("xb") as stream:
            stream.write(old.retail.canonical(data))
        print(source.digest(FILE))
    else:
        data = read()
        if args.replay:
            require(data == measure())
    for y in old.YEARS:
        print(y, totals(data, y))
