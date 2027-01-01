"""Can sparse merchant snapshots prove the recency of a fresh price crossing?"""

import argparse
import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_window_priority as prior

ref, source = prior.ref, prior.source
STEM = "lantern-latch-pulse-gap-window-witness"
PLAN = prior.PLAN.with_name(STEM + "-plan.ko.md")
CPP = Path(__file__).with_suffix(".cpp")
FILE = prior.FILE.with_name(STEM + ".json")
CPP_SHA = "259fdac1b1c907606a51a2b948c36016710b17875b099c2c4fa071e8397ee2fc"
PLAN_SHA = "9789215de9d7e78414fe6d87174c52b53218cb4e6eb5a128543ea6007cc21882"
PIN = "d94fc862a15d9bf3b5a4b602badda34d350f9a5fc752fbcc4c7c5c194bc443e4"
GAPS = ("3600", "21600")
METHODS = ("ends", "first", "last", "half", "quarter", "five", "all")
FIELDS = ("attempts", "late", "strict", "stable", "hidden", "hidden_strict")
RULES = ("inferred", "proven")


def meta():
    prior.read()
    require(source.digest(CPP) == CPP_SHA and source.digest(PLAN) == PLAN_SHA)
    return {
        "parser": ref.PARSER_SHA,
        "source": source.SHA,
        "plan": PLAN_SHA,
        "cpp": CPP_SHA,
        "reference": prior.PIN,
        "credit": dict(
            ref.CREDIT,
            changes="Simulated sparse observations between paired-device reads. Daily price watches only. No real users or checkout.",
        ),
    }


def compile_reducer(tmp):
    meta()
    exe = Path(tmp) / "witness"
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
    panels = {}
    for year in ref.YEARS:
        key, period, *parts = next(lines).split()
        require(key == "Y" and period == year)
        panels[year] = panel = dict(zip(ref.FIELDS[:10], map(int, parts), strict=True))
        panel["schedules"] = {}
        for gap in GAPS:
            panel["schedules"][gap] = schedule = {}
            for rate in prior.RATES:
                seconds, pct, *parts = next(lines).split()
                require((seconds, pct) == (gap, rate))
                values = iter(map(int, parts))
                schedule[rate] = d = {"entries": next(values), "reads": next(values)}
                for mode in METHODS:
                    d[mode] = {"intermediate": next(values)}
                    for rule in RULES:
                        d[mode][rule] = {k: next(values) for k in FIELDS}
                require(next(values, None) is None)
    require(next(lines, None) is None)
    return panels


def count(x):
    require(type(x) is int and x >= 0)


def compare(x, y):
    return all(x[k] == y[k] for k in ("attempts", "strict", "stable", "late"))


def validate(d):
    require(set(d) == {"entries", "reads", *METHODS})
    count(d["entries"])
    count(d["reads"])
    for mode in METHODS:
        row = d[mode]
        require(set(row) == {"intermediate", *RULES})
        n = row["intermediate"]
        count(n)
        if mode == "ends":
            require(n == 0)
        if mode in ("first", "last"):
            require(n <= d["reads"])
        require(n <= d["all"]["intermediate"])
        x, y = row["inferred"], row["proven"]
        for value in (x, y):
            require(set(value) == set(FIELDS))
            for v in value.values():
                count(v)
            require(d["entries"] >= value["attempts"] <= d["reads"])
            require(
                value["attempts"] - value["late"] >= value["strict"] >= value["stable"]
            )
            require(
                value["attempts"]
                >= value["hidden"]
                >= value["hidden_strict"]
                <= value["strict"]
            )
            require(
                value["attempts"] - value["hidden"]
                >= value["strict"] - value["hidden_strict"]
            )
            if mode == "ends":
                require(value["hidden"] == 0)
        require(y["late"] == 0 and x["attempts"] - x["late"] >= y["attempts"])
        require(all(y[k] <= x[k] and y[k] <= d["all"]["proven"][k] for k in FIELDS))
        require(x["attempts"] - x["late"] <= d["all"]["inferred"]["attempts"])
    require(d["all"]["inferred"]["late"] == 0)
    for key in ("strict", "stable", "hidden_strict"):
        require(d["all"]["inferred"][key] == d["all"]["proven"][key])
    for a, b in zip(
        ("ends", "half", "quarter", "five"),
        ("half", "quarter", "five", "all"),
        strict=True,
    ):
        require(d[a]["intermediate"] <= d[b]["intermediate"])
        require(all(d[a]["proven"][k] <= d[b]["proven"][k] for k in FIELDS))


def check(doc):
    expected = meta()
    require(
        set(doc) == {*expected, "panels"}
        and all(doc[k] == v for k, v in expected.items())
    )
    base = prior.read()["panels"]
    require(set(doc["panels"]) == set(ref.YEARS))
    for year, row in doc["panels"].items():
        old = base[year]
        require(set(row) == {*ref.FIELDS[:10], "schedules"})
        for k in ref.FIELDS[:10]:
            count(row[k])
            require(row[k] == old[k])
        require(set(row["schedules"]) == set(GAPS))
        for gap, rates in row["schedules"].items():
            require(set(rates) == set(prior.RATES))
            for rate, d in rates.items():
                validate(d)
                r = old["caps"][rate]
                require(d["entries"] == r["entries"] and d["reads"] <= r["reads"])
                if gap == "3600":
                    require(d["reads"] == r["reads"])
                    require(compare(d["ends"]["inferred"], r["arms"]["change"]))
                    require(compare(d["ends"]["proven"], r["arms"]["cautious"]))
                    require(compare(d["all"]["inferred"], r["arms"]["history"]))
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
        print(year, record["schedules"]["21600"]["95"]["all"])
