"""Rebuild or verify the local reconnection study with no raw rows in output."""

import argparse
import json
import subprocess
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory

from optional import patrol_hour as parent
from tools.sale_times import require, unique

ROOT = parent.ROOT
PLAN = ROOT / "research/stamp-history-plan.ko.md"
REDUCER = ROOT / "optional/stamp_history.cpp"
OUT = ROOT / "results/stamp-history.json"
PLAN_SHA = "cd48e67f1d388a7744626c55e0ea87c1ae464cf746f9a046b2324946335ffb50"
BASE_SHA = "3ed7d16a140f007712770eb19f1e5895d57c24d01a4fe08829e37f285e5014e5"
PIN = "12e4ef4329e0a580971a67d1729175a6ddf505031050de95e13f118895c4c84a"
COUNTS = [
    "anchors",
    "missing",
    "invalid",
    "changed",
    "complete",
    "absent",
    "neverAffordable",
    "firsts",
]
FIELDS = ["atOpen", "reachable", "byChange", "finalLost", "scans"]
POLICIES = ["price", "changed", "bit", "reset", "stamp", "exact", "edit"]
STATS = ["checks", "timely", "found"]
SCHEDULES = {
    "always": 1,
    **{f"gap{k}": 25 - k for k in (1, 4, 8, 12)},
    **{f"every{k}": k for k in (2, 4, 6)},
}


def compile_reducer(folder):
    # Reuse the pinned parser without modifying its source or copying it.
    require(parent.digest(parent.REDUCER) == BASE_SHA)
    base = parent.REDUCER.read_text()
    first = base.index("struct Outcomes {")
    last = base.index("struct Hour {")
    source = base[:first] + REDUCER.read_text() + base[last:]
    binary = Path(folder) / "stamp"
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
        input=source.encode(),
        check=True,
    )
    return binary


def parse(text):
    out = {"full": {}, "paper": {}}
    for line in text.splitlines():
        tag, name, *rest = line.split()
        if tag == "source":
            out[tag] = dict(
                zip(parent.ATTR.split(), map(int, [name, *rest]), strict=True)
            )
            continue
        section = out[tag]
        if name == "counts":
            section[name] = dict(zip(COUNTS, map(int, rest), strict=True))
            continue
        cases = section.setdefault(name, [])
        phase, *values = map(int, rest)
        require(phase == len(cases))
        n = len(FIELDS)
        entry = dict(zip(FIELDS, values[:n], strict=True))
        for policy in POLICIES:
            entry[policy] = dict(zip(STATS, values[n : n + 3], strict=True))
            n += 3
        require(n == len(values))
        cases.append(entry)
    return out


def reduce(binary, index, stream):
    with subprocess.Popen(
        [binary, str(index)], stdin=subprocess.PIPE, stdout=subprocess.PIPE
    ) as tool:
        try:
            while chunk := stream.read(512 * 1024):
                tool.stdin.write(chunk)
        finally:
            tool.stdin.close()
        records = tool.stdout.read().decode("ascii")
        require(tool.wait() == 0)
    return parse(records)


def package(files):
    return {
        "credit": "Le Chen, Alan Mislove, Christo Wilson (WWW 2016), An Empirical Analysis of Algorithmic Pricing on Amazon Marketplace. Aggregates from observed listings with simulated outages.",
        "source": parent.SOURCE,
        "sourceSHA": parent.SHA,
        "planSHA": PLAN_SHA,
        "baseSHA": BASE_SHA,
        "reducerSHA": parent.digest(REDUCER),
        "discountPercent": 5,
        "files": files,
    }


def compute():
    require(parent.digest(PLAN) == PLAN_SHA and parent.digest(parent.ZIP) == parent.SHA)
    files = {}
    with TemporaryDirectory() as temp:
        binary = compile_reducer(temp)
        with subprocess.Popen(
            ["pigz", "-dc", parent.ZIP], stdout=subprocess.PIPE
        ) as source:
            try:
                with tarfile.open(
                    fileobj=source.stdout, mode="r|", bufsize=262144
                ) as archive:
                    for member in archive:
                        if member.name not in ("crawl1.txt", "crawl2.txt"):
                            continue
                        key = member.name[5]
                        require(key not in files and member.isfile())
                        files[key] = reduce(binary, key, archive.extractfile(member))
                while source.stdout.read(524288):
                    pass
            finally:
                source.stdout.close()
            require(source.wait() == 0)
    require(set(files) == {"1", "2"})
    return package(files)


def check(entry, previous):
    require(set(entry) == {"source", "full", "paper"})
    require(entry["source"] == previous["source"])
    for scope in ("full", "paper"):
        section = entry[scope]
        require(set(section) == {"counts", *SCHEDULES})
        counts = section["counts"]
        old = previous[scope]
        original = old["5"]
        n = counts["complete"]
        hits = counts["firsts"]
        require(set(counts) == set(COUNTS))
        require(all(counts[k] == old["counts"][k] for k in COUNTS[:5]))
        require(counts["missing"] <= counts["absent"] <= counts["missing"] * 24)
        require(0 <= counts["neverAffordable"] <= n - hits and hits == original["hits"])
        for name, length in SCHEDULES.items():
            require(len(section[name]) == length)
            for phase, row in enumerate(section[name]):
                require(set(row) == {*FIELDS, *POLICIES})
                online = row["reachable"]
                require(0 <= row["atOpen"] <= row["byChange"] <= online <= hits)
                require(0 <= row["finalLost"] <= online - row["byChange"])
                require(online <= row["scans"] <= n * 24)
                for key in POLICIES:
                    s = row[key]
                    require(set(s) == set(STATS))
                    require(0 <= s["timely"] <= s["found"] <= online)
                    require(s["found"] <= s["checks"] <= row["scans"])
                    if key not in ("changed", "bit"):
                        require(s["timely"] == online)
                require(row["exact"]["checks"] == online)
                require(
                    online
                    <= row["stamp"]["checks"]
                    <= row["edit"]["checks"]
                    <= row["reset"]["checks"]
                    <= row["price"]["checks"]
                )
                if name.startswith("every"):
                    step = name[5:]
                    require(online == original["schedule"][step][phase])
                if name == "always":
                    require(online == row["atOpen"] == hits)
                    require(row["scans"] == original["hourlyChecks"])
                    require(row["changed"]["checks"] == original["changeChecks"])
                    require(row["changed"]["found"] == original["changeHits"])
                    require(row["stamp"]["checks"] == original["markChecks"])
                    require(row["stamp"] == row["bit"] == row["reset"] == row["edit"])


def load():
    require(parent.digest(PLAN) == PLAN_SHA and parent.digest(OUT) == PIN)
    require(parent.digest(parent.REDUCER) == BASE_SHA)
    value = json.loads(OUT.read_text(), object_pairs_hook=unique)
    prior = parent.load()
    require(set(value["files"]) == {"1", "2"} and package(value["files"]) == value)
    for key, entry in value["files"].items():
        check(entry, prior["files"][key])
    return value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--crosscheck", action="store_true")
    args = parser.parse_args()
    p = load()
    if args.crosscheck:
        require(p == compute())
    for key, entry in p["files"].items():
        section = entry["full"]
        case = section["gap8"][0]
        print(
            key,
            section["counts"]["firsts"],
            case["reachable"],
            case["bit"]["found"],
            case["reset"]["checks"],
            case["stamp"]["checks"],
        )


if __name__ == "__main__":
    main()
