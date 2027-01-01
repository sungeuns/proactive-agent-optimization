"""Post-hoc 00/99 ceiling comparison on the existing hourly listing panel."""

import argparse
import json
import subprocess
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory

from optional import patrol_hour as source
from optional import rung_history as previous
from tools.sale_times import require, unique

REDUCER = source.ROOT / "optional/rung_endings.cpp"
OUT = source.ROOT / "results/rung-endings.json"
PIN = "4087c4cc1b4a6b3b5a21fe19b36c014a7e0aff4313a3d41beff2167ff8532a39"
METHODS = ("T00", "T99", "Tboth", "T10")
RULES = ("safe", "possible")


def compile_reducer(folder):
    require(source.digest(source.REDUCER) == previous.prior.BASE_SHA)
    base = source.REDUCER.read_text()
    first = base.index("struct Outcomes {")
    last = base.index("struct Hour {")
    body = base[:first] + REDUCER.read_text() + base[last:]
    binary = Path(folder) / "endings"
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
        input=body.encode(),
        check=True,
    )
    return binary


def parse(text):
    files = {"full": {}, "paper": {}}
    for line in text.splitlines():
        scope, key, *parts = line.split()
        if scope == "source":
            meta = dict(zip(source.ATTR.split(), map(int, [key, *parts]), strict=True))
            files[scope] = {
                k: v for k, v in meta.items() if k not in ("firstDay", "lastDay")
            }
            continue
        section = files[scope]
        ns = iter(map(int, parts))
        if key == "counts":
            section[key] = {f: next(ns) for f in previous.COUNTS}
            section.update({f: next(ns) for f in previous.GOAL_COUNTS})
        elif key == "exposure":
            x = {f: next(ns) for f in ("observations", "paid", "ending00", "ending99")}
            x.update({m: {"exact": next(ns), "paid": next(ns)} for m in METHODS})
            section[key] = x
        else:
            row = {"atOpen": next(ns), "reachable": next(ns)}
            for m in METHODS:
                row[m] = {
                    rule: {f: next(ns) for f in previous.FIELDS} for rule in RULES
                }
            section[key] = row
        require(next(ns, None) is None)
    return files


def reduce(binary, index, stream):
    with subprocess.Popen(
        [binary, str(index)], stdin=subprocess.PIPE, stdout=subprocess.PIPE
    ) as child:
        try:
            while block := stream.read(524288):
                child.stdin.write(block)
        finally:
            child.stdin.close()
        output = child.stdout.read().decode("ascii")
        require(child.wait() == 0)
    return parse(output)


def package(files):
    return {
        "credit": "Le Chen, Alan Mislove, Christo Wilson (WWW 2016), An Empirical Analysis of Algorithmic Pricing on Amazon Marketplace. Post-hoc simulated price ceilings on observed listings.",
        "source": source.SOURCE,
        "sourceSHA": source.SHA,
        "analysis": "post-hoc",
        "priorSHA": previous.PIN,
        "baseSHA": previous.prior.BASE_SHA,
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
                        key = member.name[5]
                        require(key not in files and member.isfile())
                        files[key] = reduce(binary, key, archive.extractfile(member))
                while pipe.stdout.read(524288):
                    pass
            finally:
                pipe.stdout.close()
            require(pipe.wait() == 0)
    require(set(files) == {"1", "2"})
    return package(files)


def verify_policy(policy, n, reachable):
    require(set(policy) == set(RULES))
    for key, a in policy.items():
        require(set(a) == set(previous.FIELDS))
        require(all(type(x) is int for x in a.values()))
        require(0 <= a["timely"] <= a["found"] <= a["checks"] <= n)
        require(a["found"] <= reachable)
        if key == "safe":
            require(a["checks"] == a["found"] and a["spentEarly"] == 0)
        else:
            require(0 <= a["spentEarly"] <= a["checks"] - a["found"])
            require(a["found"] == a["timely"] == reachable - a["spentEarly"])


def check(file, base):
    require(
        set(file) == {"source", "full", "paper"} and file["source"] == base["source"]
    )
    for scope in ("full", "paper"):
        section = file[scope]
        old = base[scope]
        require(
            set(section)
            == {"counts", "exposure", *previous.GOAL_COUNTS, *previous.CALENDARS}
        )
        require(section["counts"] == old["counts"])
        for k in previous.GOAL_COUNTS:
            require(section[k] == old["cent"][k])
        x = section["exposure"]
        require(set(x) == {"observations", "paid", "ending00", "ending99", *METHODS})
        require(x["observations"] == 24 * section["counts"]["complete"])
        require(0 <= x["ending00"] + x["ending99"] <= x["observations"])
        require(0 <= x["paid"] <= x["observations"])
        for m in METHODS:
            require(set(x[m]) == {"exact", "paid"})
            require(0 <= x[m]["paid"] <= x["paid"])
            require(0 <= x[m]["exact"] - x[m]["paid"] <= x["observations"] - x["paid"])
        require(x["T00"]["paid"] == x["T99"]["paid"] == x["T10"]["paid"] == 0)
        require(x["Tboth"]["exact"] == x["ending00"] + x["T99"]["exact"])
        require(x["Tboth"]["paid"] == x["ending00"] - x["T00"]["exact"])
        require(x["T00"]["exact"] <= x["T10"]["exact"])
        require(x["T99"]["exact"] <= x["ending99"])
        for name in previous.CALENDARS:
            row = section[name]
            baseline = old["cent"][name]
            require(set(row) == {"atOpen", "reachable", *METHODS})
            for k in ("reachable", "atOpen"):
                require(row[k] == baseline[k])
            for m in METHODS:
                verify_policy(row[m], section["size"], row["reachable"])
            for tag, step in (("T00", "100"), ("T10", "10")):
                prior = baseline["steps"][step]
                require(row[tag]["safe"] == prior["totalSafe"])
                require(row[tag]["possible"] == prior["totalPossible"])
            # Refining an interval preserves every safe hit and cannot
            # introduce an earlier premature possible check.
            for parent in ("T00", "T99"):
                for flag in RULES:
                    for metric in ("timely", "found"):
                        require(row[parent][flag][metric] <= row["Tboth"][flag][metric])
                require(
                    row[parent]["possible"]["checks"]
                    >= row["Tboth"]["possible"]["checks"]
                )
            for metric in ("timely", "found"):
                require(
                    row["Tboth"]["safe"][metric]
                    <= row["T00"]["safe"][metric] + row["T99"]["safe"][metric]
                )


def load():
    require(source.digest(OUT) == PIN)
    data = json.loads(OUT.read_bytes(), object_pairs_hook=unique)
    require(set(data["files"]) == {"1", "2"} and package(data["files"]) == data)
    base = previous.load()["files"]
    for k, file in data["files"].items():
        check(file, base[k])
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--crosscheck", action="store_true")
    args = parser.parse_args()
    data = load()
    if args.crosscheck:
        require(compute() == data)
    for k, file in data["files"].items():
        panel = file["full"]
        always = panel["always"]
        print(
            k,
            always["reachable"],
            *(always[m]["safe"]["found"] for m in METHODS),
            panel["exposure"]["Tboth"]["paid"],
        )


if __name__ == "__main__":
    main()
