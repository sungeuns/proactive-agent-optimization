"""Check or rebuild the anonymous one-check budget study from the public panel."""

import argparse
import json
import subprocess
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory

from optional import patrol_hour as source
from optional import stamp_history as prior
from tools.sale_times import require, unique

PLAN = source.ROOT / "research/rung-history-plan.ko.md"
REDUCER = source.ROOT / "optional/rung_history.cpp"
OUT = source.ROOT / "results/rung-history.json"
PLAN_SHA = "59c30d1b6c1c66dd49874943c03b4b5a55ad41052247ff865eee03293def7ce6"
PIN = "da0c663a87417c4db6025266ccacaddd43ef1e59f35c1510f98771c0560110cb"
COUNTS = ["anchors", "missing", "invalid", "changed", "complete", "absent"]
GOAL_COUNTS = ["size", "excluded", "firsts"]
TARGETS = ("cent", "dollar")
METHODS = ("price", "free", "changed", "feeChange", "stamp", "exact")
STEPS = ("10", "100", "500")
RULES = ("feeSafe", "feePossible", "totalSafe", "totalPossible")
FIELDS = ("checks", "timely", "found", "spentEarly")
CALENDARS = ("always", "gap8", "every4")


def compile_reducer(folder):
    require(source.digest(source.REDUCER) == prior.BASE_SHA)
    base = source.REDUCER.read_text()
    first = base.index("struct Outcomes {")
    last = base.index("struct Hour {")
    body = base[:first] + REDUCER.read_text() + base[last:]
    binary = Path(folder) / "rung"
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
            # The two panel numbers identify the source files. No calendar
            # dates, prices or individual identifiers are retained.
            data = dict(zip(source.ATTR.split(), map(int, [key, *parts]), strict=True))
            files["source"] = {
                name: n
                for name, n in data.items()
                if name not in ("firstDay", "lastDay")
            }
            continue
        if key == "counts":
            files[scope]["counts"] = dict(zip(COUNTS, map(int, parts), strict=True))
            continue
        name, *values = parts
        if name == "counts":
            files[scope][key] = dict(zip(GOAL_COUNTS, map(int, values), strict=True))
            continue
        numbers = iter(map(int, values))

        def stats(numbers=numbers):
            return {k: next(numbers) for k in FIELDS}

        schedule = {"reachable": next(numbers), "atOpen": next(numbers)}
        schedule.update({m: stats() for m in METHODS})
        schedule["steps"] = {s: {rule: stats() for rule in RULES} for s in STEPS}
        require(next(numbers, None) is None)
        files[scope][key][name] = schedule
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
        "credit": "Le Chen, Alan Mislove, Christo Wilson (WWW 2016), An Empirical Analysis of Algorithmic Pricing on Amazon Marketplace. Simulated one-check policies on observed listings.",
        "source": source.SOURCE,
        "sourceSHA": source.SHA,
        "planSHA": PLAN_SHA,
        "baseSHA": prior.BASE_SHA,
        "reducerSHA": source.digest(REDUCER),
        "discountPercent": 5,
        "files": files,
    }


def compute():
    require(source.digest(PLAN) == PLAN_SHA and source.digest(source.ZIP) == source.SHA)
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


def check_calendar(row, n, hits, aligned):
    require(set(row) == {"reachable", "atOpen", "steps", *METHODS})
    reachable = row["reachable"]
    require(0 <= row["atOpen"] <= reachable <= hits)
    require(set(row["steps"]) == set(STEPS))
    exact = {
        "checks": reachable,
        "timely": reachable,
        "found": reachable,
        "spentEarly": 0,
    }
    require(row["exact"] == exact)

    def verify(name, a):
        require(set(a) == set(FIELDS) and all(type(x) is int for x in a.values()))
        require(0 <= a["timely"] <= a["found"] <= a["checks"] <= n)
        require(0 <= a["spentEarly"] <= a["checks"] - a["found"])
        require(a["found"] + a["spentEarly"] <= reachable)
        if name in ("price", "stamp", "feePossible", "totalPossible"):
            require(a["found"] + a["spentEarly"] == reachable)
            require(a["timely"] == a["found"])
        if name in ("free", "feeSafe", "totalSafe"):
            require(a["found"] == a["checks"])
        require(a["checks"] <= row["price"]["checks"])

    for m in METHODS:
        verify(m, row[m])
    finer = None
    for step in STEPS:
        methods = row["steps"][step]
        require(set(methods) == set(RULES))
        for m, values in methods.items():
            verify(m, values)
            if finer:
                # A coarser nested interval only removes certainties or adds
                # possibilities. Neither can improve first-contact success.
                require(values["timely"] <= finer[m]["timely"])
                require(values["found"] <= finer[m]["found"])
                if m.endswith("Possible"):
                    require(values["checks"] >= finer[m]["checks"])
        if aligned and int(step) <= 100:
            require(methods["totalSafe"] == exact == methods["totalPossible"])
        finer = methods


def check(data, previous):
    require(set(data) == {"source", "full", "paper"})
    require(
        data["source"]
        == {
            k: v
            for k, v in previous["source"].items()
            if k not in ("firstDay", "lastDay")
        }
    )
    for scope in ("full", "paper"):
        section = data[scope]
        history = previous[scope]
        require(set(section) == {"counts", *TARGETS})
        require(section["counts"] == {k: history["counts"][k] for k in COUNTS})
        complete = section["counts"]["complete"]
        for target in TARGETS:
            out = section[target]
            require(set(out) == {*GOAL_COUNTS, *CALENDARS})
            require(0 <= out["firsts"] <= out["size"] <= complete)
            require(out["size"] + out["excluded"] == complete)
            require(out["always"]["atOpen"] == out["firsts"])
            for name in CALENDARS:
                result = out[name]
                check_calendar(result, out["size"], out["firsts"], target == "dollar")
                if target == "cent":
                    old = history[name][0]
                    for metric in ("atOpen", "reachable"):
                        require(result[metric] == old[metric])
                    for policy in ("price", "stamp", "changed"):
                        require(result[policy]["checks"] <= old[policy]["checks"])
                    for metric in ("checks", "timely", "found"):
                        require(result["exact"][metric] == old["exact"][metric])
        cents = section["cent"]
        whole = section["dollar"]
        require(cents["firsts"] == history["counts"]["firsts"] >= whole["firsts"])
        require(cents["size"] >= whole["size"])
        for name in CALENDARS:
            # A success under the cent target's $1 ceiling implies a
            # whole-dollar opportunity. With gaps, the first such run
            # may close and reopen within the wider cent run.
            confirmed = cents[name]["steps"]["100"]["totalSafe"]["found"]
            require(confirmed <= whole["firsts"])


def load():
    require(source.digest(PLAN) == PLAN_SHA and source.digest(OUT) == PIN)
    value = json.loads(OUT.read_bytes(), object_pairs_hook=unique)
    require(set(value["files"]) == {"1", "2"} and package(value["files"]) == value)
    archived = prior.load()["files"]
    for key, entry in value["files"].items():
        check(entry, archived[key])
    return value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--crosscheck", action="store_true")
    args = parser.parse_args()
    sealed = load()
    if args.crosscheck:
        require(sealed == compute())
    for key, entry in sealed["files"].items():
        for target in TARGETS:
            always = entry["full"][target]["always"]
            print(
                key,
                target,
                always["reachable"],
                always["stamp"]["found"],
                always["steps"]["100"]["totalSafe"]["found"],
            )


if __name__ == "__main__":
    main()
