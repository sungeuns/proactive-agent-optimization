"""Public discount boundaries on two historical Marketplace quote panels."""

import argparse
import json
import subprocess
from collections import defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_market_limit as limit

market = limit.market
source, retail = market.source, market.retail
STEM = market.STEM + "-band"
PLAN = source.ROOT / "research" / f"{STEM}-plan.ko.md"
FILE = source.ROOT / "results/measured" / f"{STEM}.json"
PLAN_SHA = "034c76507f577129fc76c2433a9d9ad8c23cf70b871984f0f9d928d8c8f325c0"
PIN = "b913a10f26e9961eccd9edf0368935d85ed77240dfbdb6038bbeebaf04b7de56"
CREDIT = market.CREDIT | {
    "changes": "Public percentage cutoffs on registered Marketplace opening totals. Simulated private 5% thresholds, 10-minute arrival, no personal data or actual alerts."
}
YEARS = market.YEARS
COHORTS = {
    "all": ("silent", "other", "eligible"),
    "active": ("other", "eligible"),
    "eligible": ("eligible",),
}
PERCENT = tuple(range(1, 11))
TOPICS = {"all": None, "exact": (5,), "band": (4, 5, 6), "wide": PERCENT}
CAPS = (28, 56)
PRIMARY = "band_c28"
FIELDS = ("frames", "sent", "bytes", "announcing")
REFERENCE = (*market.PERIODIC, *(limit.name(0, 10, c) for c in CAPS))


def compile_reducer(folder):
    """Append the exact common opening total to the in-memory watch stream."""
    require(source.digest(source.REDUCER) == retail.BASE_SHA)
    require(
        source.digest(retail.REDUCER) == retail.CPP_SHA
        and source.digest(market.REDUCER) == market.CPP_SHA
    )
    base = source.REDUCER.read_text().split("int main(", 1)[0]
    original = retail.REDUCER.read_text().split("int main(", 1)[0]
    end = r"cout<<'\n';"
    require(original.split("void report()", 1)[0].count(end) == 1)
    first = original.replace(
        end, 'market(slots,p,TRAIN,STOP,MONDAY,cap);cout<<" @ "<<p[0];' + end, 1
    )
    second = first.replace("TRAIN = 28*24", "TRAIN = 14*24").replace(
        "16377*24-1", "16659*24-1"
    )
    both = "namespace panel1 {\n" + first + "}\nnamespace panel2 {\n" + second + "}\n"
    unit = base + market.REDUCER.read_text().replace("// INSERT RETAIL HERE", both)
    binary = Path(folder) / "band"
    subprocess.run(
        [
            "g++",
            "-O3",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-std=c++17",
            "-x",
            "c++",
            "-",
            "-o",
            binary,
        ],
        input=unit.encode(),
        check=True,
    )
    return binary


def parse(text, year):
    """Preserve per-merchant order and discard the temporary ordinal after grouping."""
    rows = []
    anchors = defaultdict(list)
    for line in text.splitlines():
        if line.startswith("w "):
            line, total = line.rsplit(" @ ", 1)
            anchors[int(line.split()[1])].append(int(total))
        rows.append(line)
    _, groups = market.parse("\n".join(rows), verify_prior=year == "2014")
    prices = [
        refs[i : i + 20] for refs in anchors.values() for i in range(0, len(refs), 20)
    ]
    for group, refs in zip(groups, prices, strict=True):
        require(
            all(
                r > 0 and r * 95 // 100 == row[5]
                for r, row in zip(refs, group, strict=True)
            )
        )
        yield group, refs


def crosses(reference, old, new):
    """Return all public discount boundaries crossed. No device cap is needed."""
    return tuple(p for p in PERCENT if new <= reference * (100 - p) // 100 < old)


def filter_drops(drops, refs):
    """One selected row per drop even if it traverses several public boundaries."""
    selected = {k: [] for k in TOPICS}
    visible = {k: [0] * 10 for k in TOPICS}
    for drop in drops:
        _, i, a, b = drop
        crossed = crosses(refs[i], a, b)
        for key, levels in TOPICS.items():
            if levels is None or any(p in levels for p in crossed):
                selected[key].append(drop)
                for p in crossed:
                    visible[key][p - 1] += 1
    return selected, visible


def blank():
    return {
        "counts": dict.fromkeys(market.COUNTS, 0),
        "arms": {key: dict.fromkeys(limit.FIELDS, 0) for key in REFERENCE},
        "topics": {k: dict.fromkeys(FIELDS, 0) | {"visible": [0] * 10} for k in TOPICS},
    }


def process(parts, group, refs):
    # Filter before consulting any private entries or assigning a reporting stratum.
    drops = sorted((t, i, a, b) for i, row in enumerate(group) for t, a, b in row[6])
    selected, visible = filter_drops(drops, refs)
    spans = [span for row in group for span in row[1]]
    caps = [row[5] for row in group]
    prior = limit.blank()
    limit.batch(prior, group)
    dest = parts["eligible" if spans else "other" if drops else "silent"]
    for key, n in prior["counts"].items():
        dest["counts"][key] += n
    for key, arm in dest["arms"].items():
        for field, n in prior["arms"][key].items():
            arm[field] += n
    for key, rows in selected.items():
        packets = list(market.publish(rows, 0))
        arrivals = list(market.unpack(packets, caps))
        require(
            [s for s, crossed in arrivals if crossed] == sorted({s[1] for s in spans})
        )
        traffic = dest["topics"][key]
        traffic["frames"] += len(rows)
        traffic["sent"] += len(packets)
        traffic["announcing"] += bool(packets)
        traffic["bytes"] += sum(len(body) for _, body in packets)
        for i, n in enumerate(visible[key]):
            traffic["visible"][i] += n
        for cap in CAPS:
            visits, denied = limit.schedule(arrivals, 10, cap)
            baseline = prior["arms"][limit.name(0, 10, cap)]
            require(
                len(visits) == baseline["requests"] and denied == baseline["denied"]
            )
            seen, quick, strict = limit.score(spans, visits)
            require(
                len(seen) == baseline["found"]
                and len(quick) == baseline["within3h"]
                and len(strict) == baseline["bracketed3h"]
            )


def compare(row, control, hourly):
    key, bracket = (
        ("both_within3h", "both_bracketed3h")
        if hourly
        else ("both_3h", "both_3h_bracketed")
    )
    return {
        "same95": bool(control["within3h"])
        and row[key] * 100 >= control["within3h"] * 95,
        "strict95": bool(control["bracketed3h"])
        and row[bracket] * 100 >= control["bracketed3h"] * 95,
        "tenfold": 10 * row["operations"] <= control["operations"],
        "hundredfold": 100 * row["operations"] <= control["operations"],
    }


def totals(doc, year="2014", cohort="active"):
    """Original-drop and original-entry subsets are post-hoc denominators."""
    require(year in YEARS and cohort in COHORTS)
    parts = [doc["panels"][year][s] for s in COHORTS[cohort]]
    counts = {k: sum(p["counts"][k] for p in parts) for k in market.COUNTS}
    topics = {}
    for topic in TOPICS:
        rows = [p["topics"][topic] for p in parts]
        topics[topic] = {k: sum(x[k] for x in rows) for k in FIELDS}
        topics[topic]["visible"] = [
            sum(x["visible"][i] for x in rows) for i in range(10)
        ]
    arms = {}
    for ref in REFERENCE:
        base = {f: sum(p["arms"][ref][f] for p in parts) for f in limit.FIELDS}
        base["late"] = base["found"] - base["within3h"]
        base["missed"] = counts["episodes"] - base["found"]
        if ref in market.PERIODIC:
            arms[ref] = base | {"operations": base["requests"]}
            continue
        other = base["missed"] - base["cap_missed"]
        base["expired_min"] = other - base["censored_max"]
        base["expired_max"] = other - base["censored_min"]
        # The receiver validated the same crossing seconds for every publisher.
        for topic, traffic in topics.items():
            row = base | {k: traffic[k] for k in FIELDS}
            row["operations"] = row["requests"] + row["sent"]
            row["saved_sent"] = base["sent"] - row["sent"]
            row["saved_frames"] = base["frames"] - row["frames"]
            row["vs_hourly"] = compare(row, arms["hours_1"], True)
            row["vs_3h"] = compare(row, arms["hours_3"], False)
            arms[topic + "_c" + str(limit.SETTINGS[ref][2])] = row
    return counts | {"topics": topics, "arms": arms}


def check(doc):
    require(set(doc) == {"plan", "credit", "reference", "panels"})
    require(doc["credit"] == CREDIT and doc["plan"] == PLAN_SHA == source.digest(PLAN))
    require(doc["reference"] == limit.PIN and set(doc["panels"]) == set(YEARS))
    old = limit.read()
    for year in YEARS:
        parts = doc["panels"][year]
        require(set(parts) == set(COHORTS["all"]))
        for label, part in parts.items():
            require(
                set(part) == {"counts", "topics", "arms"}
                and set(part["arms"]) == set(REFERENCE)
            )
            require(
                set(part["counts"]) == set(market.COUNTS)
                and set(part["topics"]) == set(TOPICS)
            )
            c = part["counts"]
            require(all(type(n) is int and n >= 0 for n in c.values()))
            require(c["silent"] == (c["catalogs"] if label == "silent" else 0))
            require(c["frames"] == part["topics"]["all"]["frames"])
            require(c["catalogs"] - c["silent"] == part["topics"]["all"]["announcing"])
            require(
                part["topics"]["exact"]["announcing"]
                == (c["catalogs"] if label == "eligible" else 0)
            )
            for k, x in part["topics"].items():
                require(set(x) == {*FIELDS, "visible"} and len(x["visible"]) == 10)
                require(
                    all(
                        type(n) is int and n >= 0
                        for n in [*(x[f] for f in FIELDS), *x["visible"]]
                    )
                )
                require(x["announcing"] <= min(x["sent"], part["counts"]["catalogs"]))
                require(x["sent"] <= x["frames"] and x["bytes"] == 16 * x["frames"])
                require(
                    x["visible"][4] == c["episodes"]
                    and max(x["visible"]) <= x["frames"]
                )
                for p in TOPICS[k] or PERCENT:
                    require(
                        x["visible"][p - 1] == part["topics"]["all"]["visible"][p - 1]
                    )
            for key in REFERENCE:
                require(set(part["arms"][key]) == set(limit.FIELDS))
                require(
                    all(type(v) is int and v >= 0 for v in part["arms"][key].values())
                )
                row = part["arms"][key]
                if key in market.PERIODIC:
                    require(
                        row["requests"] == len(market.PERIODIC[key]) * c["catalogs"]
                    )
                else:
                    require(
                        all(
                            row[k] == part["topics"]["all"][k]
                            for k in ("frames", "sent", "bytes")
                        )
                    )
                    require(
                        c["catalogs"]
                        <= row["requests"]
                        <= c["catalogs"] + c["episodes"]
                    )
            require(part["topics"]["exact"]["frames"] == part["counts"]["episodes"])
            for k in FIELDS:
                levels = [
                    part["topics"][t][k] for t in ("exact", "band", "wide", "all")
                ]
                require(levels == sorted(levels))
            for i in range(10):
                levels = [
                    part["topics"][t]["visible"][i]
                    for t in ("exact", "band", "wide", "all")
                ]
                require(levels == sorted(levels))
        for cohort in COHORTS:
            report = totals(doc, year, cohort)
            previous = limit.totals(old, year, active=cohort != "all")
            require(report["episodes"] == previous["episodes"])
            if cohort != "eligible":
                require(all(report[k] == previous[k] for k in market.COUNTS))
            for ref in REFERENCE:
                keys = (
                    [ref]
                    if ref in market.PERIODIC
                    else [f"{t}_c{limit.SETTINGS[ref][2]}" for t in TOPICS]
                )
                for key in keys:
                    row = report["arms"][key]
                    for field, n in previous["arms"][ref].items():
                        if cohort == "eligible" and field in (
                            "requests",
                            "operations",
                            "sent",
                            "bytes",
                            "frames",
                        ):
                            continue
                        if (
                            key != ref
                            and not key.startswith("all_")
                            and field in ("operations", "sent", "bytes", "frames")
                        ):
                            continue
                        require(row[field] == n)
    return doc


def measure():
    require(source.digest(PLAN) == PLAN_SHA and source.digest(source.ZIP) == source.SHA)
    with TemporaryDirectory() as tmp:
        binary = compile_reducer(tmp)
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
        YEARS, raw.stdout.decode("ascii").split("NEXT\n"), strict=True
    ):
        panels[year] = {k: blank() for k in COHORTS["all"]}
        for group, refs in parse(text, year):
            process(panels[year], group, refs)
    return check(
        {"plan": PLAN_SHA, "credit": CREDIT, "reference": limit.PIN, "panels": panels}
    )


def read():
    require(source.digest(FILE) == PIN)
    doc = json.loads(FILE.read_bytes(), object_pairs_hook=unique)
    require(retail.canonical(doc) == FILE.read_bytes())
    return check(doc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_mutually_exclusive_group()
    for flag in ("measure", "replay", "verify"):
        actions.add_argument("--" + flag, action="store_true")
    args = parser.parse_args()
    if args.measure:
        result = measure()
        with FILE.open("xb") as sink:
            sink.write(retail.canonical(result))
        print(source.digest(FILE))
    else:
        result = read()
        if args.replay:
            require(measure() == result)
    for year in YEARS:
        print(year, totals(result, year)["arms"][PRIMARY])
