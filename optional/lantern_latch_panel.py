"""Delayed first offer alerts, with the same source selection as patrol_hour."""

import argparse
import json
import subprocess
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory

from optional import patrol_hour as source
from tools.sale_times import require, unique

PLAN = source.ROOT / "research/lantern-latch-panel-plan.ko.md"
REDUCER = Path(__file__).with_suffix(".cpp")
OUT = source.ROOT / "results/measured/lantern-latch-panel.json"
PLAN_SHA = "fed2f3b74ccfbf941d8cd52f779fe2feb20881f9acabf1195d524659e83d9ccd"
BASE_SHA = "3ed7d16a140f007712770eb19f1e5895d57c24d01a4fe08829e37f285e5014e5"
PIN = "828f132974e85366f67fd5e0f446b3eb7505edad14e9936deb717af49a4ce86f"
DELAYS = ("1", "2", "4")
COUNTS = ["anchors", "missing", "invalid", "changed", "complete", "hits", "shipping"]
OUTCOMES = [
    "expired",
    "above",
    "returnedSame",
    "returnedOther",
    "same",
    "cheaper",
    "dearer",
]
DETAIL = ["unchanged", "feeOnly", "feeAbove", "peakAllowed"]


def compile_reducer(folder):
    require(source.digest(source.REDUCER) == BASE_SHA)
    base = source.REDUCER.read_text()
    first, last = base.index("struct Outcomes {"), base.index("struct Hour {")
    binary = Path(folder) / "latch"
    subprocess.run(
        [
            "g++",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-std=c++17",
            "-O3",
            "-x",
            "c++",
            "-",
            "-o",
            binary,
        ],
        input=(base[:first] + REDUCER.read_text() + base[last:]).encode(),
        check=True,
    )
    return binary


def parse(text):
    result = {"full": {}, "paper": {}}
    for line in text.splitlines():
        scope, *rest = line.split()
        if scope == "source":
            require(scope not in result)
            result[scope] = dict(zip(source.ATTR.split(), map(int, rest), strict=True))
        else:
            key, *numbers = rest
            require(scope in ("full", "paper") and key not in result[scope])
            fields = COUNTS if key == "counts" else OUTCOMES + DETAIL
            result[scope][key] = dict(zip(fields, map(int, numbers), strict=True))
    return result


def reduce(binary, index, stream):
    with subprocess.Popen(
        [binary, str(index)], stdin=subprocess.PIPE, stdout=subprocess.PIPE
    ) as child:
        try:
            while data := stream.read(524288):
                child.stdin.write(data)
        finally:
            child.stdin.close()
        rows = child.stdout.read().decode("ascii")
        require(child.wait() == 0)
    return parse(rows)


def policies(row):
    """Outcomes per first alert. A re-entry cannot redeem the original alert."""
    hits = sum(row[key] for key in OUTCOMES)
    live = row["peakAllowed"]
    same = row["same"]
    reentry = row["returnedSame"] + row["returnedOther"]

    def result(valid, wrong):
        return {"valid": valid, "wrong": wrong, "held": hits - valid - wrong}

    return {
        "cached": result(same, hits - row["expired"] - same),
        "unchanged": result(row["unchanged"], 0),
        "equal": result(same, row["returnedSame"]),
        "current": result(live, reentry),
        "continuous": result(live, 0),
    }


def check(panel, prior):
    require(set(panel) == {"full", "paper", "source"})
    require(panel["source"] == prior["source"])
    for scope in ("full", "paper"):
        subset, original = panel[scope], prior[scope]
        require(set(subset) == {"counts", *DELAYS})
        counts = subset["counts"]
        require(
            counts
            == {
                f: original["counts"][f]
                if f in original["counts"]
                else original["5"][f]
                for f in COUNTS
            }
        )
        hits = counts["hits"]
        expired, unchanged, live = 0, hits, hits
        for offset in DELAYS:
            row = subset[offset]
            require(set(row) == set(OUTCOMES + DETAIL))
            require(all(type(n) is int and n >= 0 for n in row.values()))
            require(sum(row[f] for f in OUTCOMES) == hits)
            require(row["peakAllowed"] == row["same"] + row["cheaper"] + row["dearer"])
            require(row["unchanged"] <= row["same"])
            for policy in policies(row).values():
                require(min(policy.values()) >= 0 and sum(policy.values()) == hits)
            require(row["feeAbove"] <= min(row["feeOnly"], row["above"]))
            require(
                row["feeOnly"] - row["feeAbove"]
                <= row["cheaper"] + row["dearer"] + row["returnedOther"]
            )
            require(
                expired <= row["expired"]
                and unchanged >= row["unchanged"]
                and live >= row["peakAllowed"]
            )
            expired, unchanged, live = (
                row["expired"],
                row["unchanged"],
                row["peakAllowed"],
            )
            if offset == "1":
                require(live == original["5"]["delayed"])
                require(row["above"] == original["5"]["singleClosed"])
                require(row["returnedSame"] == row["returnedOther"] == 0)


def package(files):
    require(
        source.digest(PLAN) == PLAN_SHA and source.digest(source.REDUCER) == BASE_SHA
    )
    require(set(files) == {"1", "2"})
    old = source.load()["files"]
    for key, panel in files.items():
        check(panel, old[key])
    return {
        "credit": "Chen, Mislove and Wilson (WWW 2016), An Empirical Analysis of Algorithmic Pricing on Amazon Marketplace. Derived hourly counts for simulated display delays. No offer rows.",
        "source": source.SOURCE,
        "sourceSHA": source.SHA,
        "priorSHA": source.PIN,
        "planSHA": PLAN_SHA,
        "readerSHA": BASE_SHA,
        "reducerSHA": source.digest(REDUCER),
        "discountPercent": 5,
        "files": files,
    }


def compute():
    require(source.digest(source.ZIP) == source.SHA)
    files = {}
    with TemporaryDirectory() as temp:
        binary = compile_reducer(temp)
        with subprocess.Popen(
            ["pigz", "-dc", source.ZIP], stdout=subprocess.PIPE
        ) as pipe:
            try:
                with tarfile.open(
                    fileobj=pipe.stdout, mode="r|", bufsize=262144
                ) as archive:
                    for member in archive:
                        if member.name not in ("crawl1.txt", "crawl2.txt"):
                            continue
                        index = member.name[5]
                        require(index not in files and member.isfile())
                        with archive.extractfile(member) as stream:
                            files[index] = reduce(binary, index, stream)
                        print(index, files[index]["full"]["counts"], flush=True)
                while pipe.stdout.read(524288):
                    pass
            finally:
                pipe.stdout.close()
            require(pipe.wait() == 0)
    return package(files)


def load():
    require(source.digest(OUT) == PIN)
    data = json.loads(OUT.read_bytes(), object_pairs_hook=unique)
    require(data == package(data["files"]))
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--crosscheck", action="store_true")
    args = parser.parse_args()
    data = load()
    if args.crosscheck:
        require(compute() == data)
    for key, panel in data["files"].items():
        for delay in DELAYS:
            row = panel["full"][delay]
            print(key, delay, policies(row))
