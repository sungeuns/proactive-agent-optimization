"""Audit observable attempts and forward-only prioritization. No listing exports."""

import argparse
import json
import subprocess
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_window_recheck_retail as ref

source = ref.source
STEM = "lantern-latch-pulse-gap-window-priority"
PLAN = ref.PLAN.with_name(STEM + "-plan.ko.md")
CPP = Path(__file__).with_suffix(".cpp")
FILE = ref.FILE.with_name(STEM + ".json")
ENGINE = source.ROOT / "tools" / (STEM.replace("-", "_") + ".cjs")
CPP_SHA = "b07e3ab5718534bab93563b4e2abf87c1a3d9b1aadad158c4e28206bddeb04c2"
PLAN_SHA = "bc0e0624bb030443d7882808ff6545a82339a0d31f015d3dc8df2ed5189d6356"
PIN = "b102e03a09e06d157a9a290edefb1ec02bbd524bcbacfe57af2ba95429d7ca1b"
RATES = ("99", "95", "90")
POLICIES = ("change", "cautious", "reminder", "history", "recorder", "daily_first")
METRICS = ("attempts", "duplicates", "late", "timely", "strict", "stable")
GROUPS = ("seller", "pair")
SCORES = ("frequency", "changes", "hidden")
LIMITS = ("1", "5", "10", "0")
OUTCOME = ("registered", "timely", "strict", "stable")
VOLUME = ("eligible", "active", "benefit", "maximum", "new", "positive", "peak")


def meta():
    ref.read()
    followup = PLAN.with_name(STEM + "-sensitivity-plan.ko.md")
    require(
        source.digest(followup)
        == "88ebde7809bef94d67ea41be033f2da193c6cbf97166c8456c9986a2f6e0ed1d"
    )
    require(source.digest(CPP) == CPP_SHA and source.digest(PLAN) == PLAN_SHA)
    return {
        "parser": ref.PARSER_SHA,
        "source": source.SHA,
        "plan": PLAN_SHA,
        "additional": source.digest(followup),
        "cpp": CPP_SHA,
        "reference": ref.PIN,
        "credit": dict(
            ref.CREDIT,
            changes="Simulated daily watches and 14-day selection. Aggregate price observations only. No cart, dispatch or user outcomes.",
        ),
    }


def compile_reducer(tmp):
    meta()
    exe = Path(tmp) / "priority"
    unit = source.REDUCER.read_text().split("using Day =", 1)[0] + CPP.read_text()
    subprocess.run(
        [
            "g++",
            "-std=c++17",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-O3",
            "-x",
            "c++",
            "-",
            "-o",
            exe,
        ],
        input=unit.encode(),
        check=True,
    )
    return exe


def parse(raw):
    lines = iter(raw.splitlines())

    def row(prefix, *chunks):
        parts = next(lines).split()
        require(parts[: len(prefix)] == prefix)
        nums = list(map(int, parts[len(prefix) :]))
        require(all(n >= 0 for n in nums))
        require(len(nums) == sum(map(len, chunks)))
        result = []
        for fields in chunks:
            result.append(dict(zip(fields, nums[: len(fields)], strict=True)))
            nums = nums[len(fields) :]
        return result

    result = {}
    for year in ref.YEARS:
        (record,) = row(["Y", year], ref.FIELDS[:10])
        result[year] = record
        record["caps"] = {}
        for cap in RATES:
            outcome, *arms = row(
                ["A", cap],
                ("entries", "reads", "reminder_only_stable", "history_only_stable"),
                *([METRICS] * len(POLICIES)),
            )
            record["caps"][cap] = outcome
            outcome["arms"] = dict(zip(POLICIES, arms, strict=True))
            for g, name in enumerate(GROUPS):
                group, known, cold = row(["G", str(g), cap], VOLUME, OUTCOME, OUTCOME)
                group.update(known=known, cold=cold)
                outcome[name] = group
                for idx, signal in enumerate(SCORES):
                    group[signal] = {}
                    for percent in LIMITS:
                        share, head, edge = row(
                            ["S", str(g), cap, str(idx), percent],
                            ("slots", "cutoff", "above", "tied", "success", "border"),
                            OUTCOME,
                            OUTCOME,
                        )
                        share.update(head=head, edge=edge)
                        group[signal][percent] = share
    require(next(lines, None) is None)
    return result


def selected(bucket, metric="strict"):
    """Uniform selection at the cutoff. Retain fractions until presentation."""
    return Fraction(bucket["head"][metric]) + Fraction(
        bucket["edge"][metric] * (bucket["slots"] - bucket["above"]),
        bucket["tied"] or 1,
    )


def lift(group, bucket, metric="strict"):
    denominator = group["known"][metric] * bucket["slots"]
    return (
        selected(bucket, metric) * group["eligible"] / denominator
        if denominator
        else None
    )


def check_group(group):
    require(set(group) == {*VOLUME, *SCORES, "known", "cold"})
    n = group["eligible"]
    require(n >= group["positive"] >= 0 and 0 <= group["peak"] <= group["maximum"])
    require(group["peak"] <= selected(group["hidden"]["0"]))
    require(n >= group["active"] >= group["benefit"] >= 0)
    require(
        group["active"] <= group["known"]["registered"]
        and group["new"] <= group["cold"]["registered"]
    )
    require(
        group["maximum"]
        <= group["known"]["strict"]
        <= group["benefit"] * group["maximum"]
    )
    require((group["benefit"] == 0) == (group["maximum"] == 0))
    for part in ("known", "cold"):
        require(set(group[part]) == set(OUTCOME))
        d = group[part]
        require(d["timely"] >= d["strict"] >= d["stable"] >= 0)
    for score in SCORES:
        require(set(group[score]) == set(LIMITS))
        last = dict.fromkeys(OUTCOME, 0)
        cutoff = None
        for share in LIMITS:
            b = group[score][share]
            require(
                set(b)
                == {
                    "slots",
                    "cutoff",
                    "above",
                    "tied",
                    "success",
                    "border",
                    "head",
                    "edge",
                }
            )
            require(
                b["slots"]
                == (group["positive"] if share == "0" else (n * int(share) + 99) // 100)
            )
            require(0 <= b["success"] <= min(b["above"], b["head"]["strict"]))
            require(0 <= b["border"] <= min(b["tied"], b["edge"]["strict"]))
            require(b["success"] + b["border"] <= group["benefit"])
            if share == "0":
                cutoff = None
                last = dict.fromkeys(OUTCOME, 0)
            require(0 <= b["above"] <= b["slots"] <= b["above"] + b["tied"] <= n)
            require(
                (b["slots"] == 0 and b["tied"] == 0)
                or (b["above"] < b["slots"] and b["tied"] > 0)
            )
            require(cutoff is None or cutoff >= b["cutoff"])
            cutoff = b["cutoff"]
            for part in ("head", "edge"):
                require(set(b[part]) == set(OUTCOME))
                require(
                    b[part]["timely"] >= b[part]["strict"] >= b[part]["stable"] >= 0
                )
            for key in OUTCOME:
                v = selected(b, key)
                require(
                    last[key]
                    <= v
                    <= b["head"][key] + b["edge"][key]
                    <= group["known"][key]
                )
                last[key] = v


def check_period(row):
    require(set(row) == {*ref.FIELDS[:10], "caps"} and set(row["caps"]) == set(RATES))
    require(row["rows"] >= row["in_period"] >= row["scans"] >= row["products"] >= 0)
    for cap in RATES:
        r = row["caps"][cap]
        require(
            set(r)
            == {
                *GROUPS,
                "arms",
                "entries",
                "reads",
                "reminder_only_stable",
                "history_only_stable",
            }
        )
        require(row["adjacent"] >= r["reads"] == row["caps"]["95"]["reads"])
        require(row["adjacent"] >= r["entries"] >= 0)
        a = r["arms"]
        require(set(a) == set(POLICIES))
        for name, score in a.items():
            require(
                set(score) == set(METRICS)
                and all(type(v) is int and v >= 0 for v in score.values())
            )
            require(
                r["reads"]
                >= score["attempts"]
                == score["duplicates"] + score["late"] + score["timely"]
            )
            require(
                score["stable"] <= score["strict"] <= score["timely"] <= r["entries"]
            )
            if name != "reminder":
                require(score["duplicates"] == 0)
            if name in ("history", "cautious", "recorder", "daily_first"):
                require(score["late"] == 0)
        require(a["recorder"] == a["history"])
        require(a["daily_first"]["attempts"] <= row["registered"])
        require(all(a["daily_first"][k] <= a["history"][k] for k in METRICS))
        for k in ("timely", "strict", "stable"):
            require(
                a["cautious"][k]
                <= a["change"][k]
                <= min(a["reminder"][k], a["history"][k])
            )
        for k in ("timely", "strict"):
            require(a["reminder"][k] <= a["history"][k])
        require(
            a["reminder"]["stable"] - r["reminder_only_stable"]
            == a["history"]["stable"] - r["history_only_stable"]
            >= 0
        )
        for name in GROUPS:
            d = r[name]
            check_group(d)
            require(
                d["known"]["registered"] + d["cold"]["registered"] <= row["registered"]
            )
            for k in ("timely", "strict", "stable"):
                require(
                    d["known"][k] + d["cold"][k] <= a["history"][k] - a["change"][k]
                )
            for score in SCORES:
                for share in LIMITS:
                    for key in ("slots", "above", "tied", "cutoff"):
                        require(
                            d[score][share][key]
                            == row["caps"]["95"][name][score][share][key]
                        )
        for k in OUTCOME:
            require(
                sum(r["seller"][p][k] for p in ("known", "cold"))
                == sum(r["pair"][p][k] for p in ("known", "cold"))
            )


def check(doc):
    baseline = meta()
    require(
        set(doc) == {*baseline, "panels"}
        and all(doc[k] == v for k, v in baseline.items())
    )
    require(set(doc["panels"]) == set(ref.YEARS))
    prior = ref.read()["panels"]
    for year, row in doc["panels"].items():
        check_period(row)
        r = row["caps"]["95"]
        old = prior[year]
        require(all(row[k] == old[k] for k in ref.FIELDS[:10]))
        prev = old["arms"]["hour_either"]
        require(r["entries"] == old["entries"] and r["reads"] == prev["reads"])
        for policy, name in (("change", "current"), ("history", "history")):
            require(r["arms"][policy]["timely"] == prev["all"][name])
            require(r["arms"][policy]["strict"] == prev["all"]["guarded_" + name])
    return doc


def measure():
    require(source.digest(source.ZIP) == source.SHA)
    with TemporaryDirectory() as d:
        exe = compile_reducer(d)
        with subprocess.Popen(
            [
                "tar",
                "--use-compress-program=pigz",
                "-xOf",
                source.ZIP,
                "crawl1.txt",
                "crawl2.txt",
            ],
            stdout=subprocess.PIPE,
        ) as proc:
            try:
                raw = subprocess.check_output([exe], stdin=proc.stdout)
            finally:
                proc.stdout.close()
            require(proc.wait() == 0)
    return check(meta() | {"panels": parse(raw.decode("ascii"))})


def read():
    raw = FILE.read_bytes()
    require(source.digest(FILE) == PIN)
    doc = json.loads(raw, object_pairs_hook=unique)
    require(raw == ref.canonical(doc))
    return check(doc)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    group = cli.add_mutually_exclusive_group()
    group.add_argument("--measure", action="store_true")
    group.add_argument("--replay", action="store_true")
    args = cli.parse_args()
    if args.measure:
        data = measure()
        with FILE.open("xb") as out:
            out.write(ref.canonical(data))
        print(source.digest(FILE))
    else:
        data = read()
        if args.replay:
            require(data == measure())
    for year, record in data["panels"].items():
        cap = record["caps"]["95"]
        d = cap["seller"]
        print(year, cap["arms"]["history"], d["known"], lift(d, d["hidden"]["5"]))
