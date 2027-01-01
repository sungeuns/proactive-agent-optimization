"""Subhourly Marketplace quote returns and available displays. Aggregate only."""

import argparse
import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.sale_times import require, unique

from . import patrol_hour as source

STEM = "lantern-latch-pulse-gap-window-recheck-retail"
PLAN = source.ROOT / "research" / (STEM + "-plan.ko.md")
FILE = source.ROOT / "results" / "measured" / (STEM + ".json")
CPP = Path(__file__).with_suffix(".cpp")
PARSER_SHA = "3ed7d16a140f007712770eb19f1e5895d57c24d01a4fe08829e37f285e5014e5"
CPP_SHA = "9ff3c54659eedef61c3df42a1bdc671fa2ddb2130b1acee0a50d9e01b18c9c2f"
PLAN_SHA = "653639b52b103adc996736bde16796bc82c3a2a17c7a69d38cd4385a77a79fbc"
PIN = "344bdc4d78ae2b9cf277408475dbde0e02896ece92bb9a77544c29bce4f15316"
YEARS = ("2014", "2015")
MODES = (
    "all_online",
    "all_primary",
    "all_either",
    "hour_online",
    "hour_primary",
    "hour_either",
)
FIELDS = [
    "rows",
    "in_period",
    "products",
    "scans",
    "scan_conflicts",
    "invalid_opening",
    "registered",
    "gaps",
    "broken",
    "adjacent",
    "entries",
    "repeat",
    "same_total",
    "single",
]
METRICS = ["denominator", "current", "history", "guarded_current", "guarded_history"]
CREDIT = {
    "authors": "Le Chen, Alan Mislove, Christo Wilson. An Empirical Analysis of Algorithmic Pricing on Amazon Marketplace. WWW 2016, Montreal, Canada.",
    "source": source.SOURCE,
    "changes": "Subhourly seller-product quote sequences including shipping. Synthetic daily watches, price limits and display outages. No identifiers, listings, real messages or user actions.",
}


def meta():
    require(source.digest(source.REDUCER) == PARSER_SHA)
    require(source.digest(CPP) == CPP_SHA)
    require(source.digest(PLAN) == PLAN_SHA)
    return {
        "parser": PARSER_SHA,
        "cpp": CPP_SHA,
        "plan": PLAN_SHA,
        "source": source.SHA,
        "credit": CREDIT,
    }


def compile_reducer(folder):
    meta()
    binary = Path(folder) / "retail"
    unit = source.REDUCER.read_text().split("using Day =", 1)[0] + CPP.read_text()
    subprocess.run(
        [
            "g++",
            "-std=c++17",
            "-O3",
            "-Wall",
            "-Wextra",
            "-Werror",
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


def parse(raw):
    lines = raw.splitlines()
    require(len(lines) == 14)
    periods = {}
    for offset, year in enumerate(YEARS):
        y, *v = lines[7 * offset].split()
        require(y == year)
        periods[year] = rec = dict(zip(FIELDS, map(int, v), strict=True))
        rec["arms"] = {}
        for i, mode in enumerate(MODES):
            index, reads, *parts = map(int, lines[7 * offset + i + 1].split())
            require(index == i and len(parts) == 10)
            rec["arms"][mode] = {
                "reads": reads,
                "all": dict(zip(METRICS, parts[:5], strict=True)),
                "repeat": dict(zip(METRICS, parts[5:], strict=True)),
            }
    return periods


def check_period(r):
    def natural(x):
        return type(x) is int and x >= 0

    require(set(r) == set(FIELDS) | {"arms"} and all(natural(r[k]) for k in FIELDS))
    require(r["rows"] >= r["in_period"] >= r["scans"] >= r["products"])
    require(r["registered"] >= r["gaps"] + r["broken"])
    require(r["adjacent"] >= r["entries"] >= r["repeat"] >= r["same_total"])
    require(r["entries"] >= r["single"])
    arms = r["arms"]
    require(set(arms) == set(MODES) and arms["all_online"]["reads"] == r["adjacent"])
    for s in arms.values():
        require(set(s) == {"reads", "all", "repeat"} and natural(s["reads"]))
        for field, den in (("all", "entries"), ("repeat", "repeat")):
            v = s[field]
            require(set(v) == set(METRICS) and all(natural(x) for x in v.values()))
            require(
                r[den]
                == v["denominator"]
                >= v["history"]
                >= v["current"]
                >= v["guarded_current"]
            )
            require(v["history"] <= s["reads"])
            require(v["history"] >= v["guarded_history"] >= v["guarded_current"])
        require(all(s["repeat"][m] <= s["all"][m] for m in METRICS))
        require(s["all"]["guarded_history"] <= r["entries"] - r["single"])
    for which in ("all", "repeat"):
        a = arms["all_online"][which]
        require(
            a["current"] == a["history"]
            and a["guarded_current"] == a["guarded_history"]
        )
        for m in ("history", "guarded_history"):
            for i in (0, 3):
                one, on, two = [
                    arms[k][which][m] for k in (MODES[i + 1], MODES[i], MODES[i + 2])
                ]
                require(one <= two <= on)
            require(
                all(
                    arms[MODES[i + 3]][which][m] <= arms[MODES[i]][which][m]
                    for i in range(3)
                )
            )


def check(doc):
    require(
        set(doc) == {*meta(), "panels"} and all(doc[k] == x for k, x in meta().items())
    )
    require(set(doc["panels"]) == set(YEARS))
    original = source.load()
    for i, year in enumerate(YEARS, 1):
        r = doc["panels"][year]
        check_period(r)
        require(r["rows"] == original["files"][str(i)]["source"]["rows"])
    return doc


def canonical(doc):
    return (json.dumps(doc, sort_keys=True, separators=(",", ":")) + "\n").encode(
        "ascii"
    )


def read():
    require(source.digest(FILE) == PIN)
    data = FILE.read_bytes()
    doc = json.loads(data, object_pairs_hook=unique)
    require(canonical(doc) == data)
    return check(doc)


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


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    flags = parser.add_mutually_exclusive_group()
    flags.add_argument("--measure", action="store_true")
    flags.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.measure:
        doc = measure()
        with FILE.open("xb") as out:
            out.write(canonical(doc))
        print(source.digest(FILE))
    else:
        doc = read()
        if args.replay:
            require(measure() == doc)
    for year, row in doc["panels"].items():
        print(year, row["entries"], row["repeat"], row["arms"]["all_either"])
