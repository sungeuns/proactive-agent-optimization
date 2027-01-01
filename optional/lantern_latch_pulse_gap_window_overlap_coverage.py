"""How often does a rolling observation limit lose a device's previous cursor?"""

import argparse
import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_window_overlap as previous

ref, source, RATES, GAPS = previous.ref, previous.source, previous.rates, previous.GAPS
STEM = previous.STEM + "-coverage"
PLAN = previous.PLAN.with_name(STEM + "-plan.ko.md")
CPP = Path(__file__).with_suffix(".cpp")
FILE = previous.FILE.with_name(STEM + ".json")
CPP_SHA = "0d9a0ed3cac09a29f2177052eba296b738def56649ff86585723dbd50bc50603"
PLAN_SHA = "0d6b3afbf3eea3c0dcc9fccdbebe8e62274634991062d881a6a584c0bc061d74"
PIN = "bd020973632f2ad8e8d8996a3f3983fc310c05cc87f9c4b94c803bf45db30fd5"
LIMITS = ("2", "4", "8", "16", "33")
VALUES = ("unique", "strict", "hidden", "hidden_strict", "stable")
POLICIES = ("reset", "stop")
COUNTS = ("gaps", "halts", "stopped")


def meta():
    previous.meta()
    require(source.digest(CPP) == CPP_SHA and source.digest(PLAN) == PLAN_SHA)
    return {
        "plan": PLAN_SHA,
        "cpp": CPP_SHA,
        "parser": ref.PARSER_SHA,
        "registration": previous.CPP_SHA,
        "reference": previous.PIN,
        "source": source.SHA,
        "credit": dict(
            ref.CREDIT,
            changes="Simulated bounded price sheets with daily enrollment. Aggregate cursor distances and lost price opportunities only.",
        ),
    }


def unit():
    # Preserve the pinned parser and the exact allocation of the two outages.
    # Only the per-registration scorer changes.
    meta()
    original = previous.CPP.read_text()
    prefix = original.split("struct Cost {", 1)[0]
    panel = original[original.index("struct Panel {") :]
    fields = panel[: panel.index("    void stop(const Watch&")].replace(
        "    Summary packet;\n", ""
    )
    tail = panel[panel.index("    void stop() {") :]
    return "".join(
        (
            source.REDUCER.read_text().split("using Day =", 1)[0],
            prefix,
            CPP.read_text(),
            fields,
            "    void stop(const Watch& w) { replay(w,data); }\n",
            tail,
        )
    )


def compile_reducer(tmp):
    exe = Path(tmp) / "coverage"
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
        input=unit().encode(),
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
            seconds, *parts = next(lines).split()
            require(seconds == gap)
            values = iter(map(int, parts))
            panel["schedules"][gap] = s = {
                "reads": next(values),
                "max_distance": next(values),
                "caps": {rate: {k: next(values) for k in VALUES} for rate in RATES},
                "limits": {},
            }
            for n in LIMITS:
                s["limits"][n] = row = {k: next(values) for k in COUNTS}
                row["caps"] = {
                    rate: {rule: {k: next(values) for k in VALUES} for rule in POLICIES}
                    for rate in RATES
                }
            require(next(values, None) is None)
    require(next(lines, None) is None)
    return panels


def natural(n):
    require(type(n) is int and n >= 0)


def score(a):
    require(set(a) == set(VALUES))
    for n in a.values():
        natural(n)
    require(a["unique"] >= a["strict"] >= a["stable"])
    require(a["unique"] >= a["hidden"] >= a["hidden_strict"] <= a["strict"])
    require(a["unique"] - a["hidden"] >= a["strict"] - a["hidden_strict"])


def subset(small, big):
    score({k: big[k] - small[k] for k in VALUES})


def validate(s):
    require(set(s) == {"reads", "max_distance", "limits", "caps"})
    reads = s["reads"]
    natural(reads)
    natural(s["max_distance"])
    require(bool(reads) == bool(s["max_distance"]))
    require(set(s["limits"]) == set(LIMITS) and set(s["caps"]) == set(RATES))
    for b in s["caps"].values():
        score(b)
        require(b["unique"] <= reads)
    last = None
    for n in LIMITS:
        r = s["limits"][n]
        require(set(r) == {*COUNTS, "caps"} and set(r["caps"]) == set(RATES))
        for k in COUNTS:
            natural(r[k])
        require(reads >= r["stopped"] >= r["gaps"] >= r["halts"])
        require(all(bool(r[k]) == (s["max_distance"] >= int(n)) for k in COUNTS))
        if last:
            require(all(last[k] >= r[k] for k in COUNTS))
        for rate, arms in r["caps"].items():
            require(set(arms) == set(POLICIES))
            for k, a in arms.items():
                score(a)
                subset(a, s["caps"][rate])
                require(a["unique"] <= r["gaps" if k == "reset" else "stopped"])
                if last:
                    subset(a, last["caps"][rate][k])
            subset(arms["reset"], arms["stop"])
        last = r


def check(doc):
    expected = meta()
    require(
        set(doc) == {*expected, "panels"}
        and all(doc[k] == v for k, v in expected.items())
    )
    prior = previous.read()["panels"]
    require(set(doc["panels"]) == set(prior))
    for year, row in doc["panels"].items():
        old = prior[year]
        require(set(row) == set(old))
        for k in ref.FIELDS[:10]:
            natural(row[k])
            require(row[k] == old[k])
        require(set(row["schedules"]) == set(GAPS))
        for gap, s in row["schedules"].items():
            validate(s)
            base = old["schedules"][gap]
            require(s["reads"] == base["reads"])
            require(s["max_distance"] <= row["adjacent"])
            require(all(x["halts"] <= row["registered"] for x in s["limits"].values()))
            for rate, scorecard in s["caps"].items():
                require(
                    all(
                        scorecard[k] == base["caps"][rate]["arms"]["exact"][k]
                        for k in VALUES
                    )
                )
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
    for year, row in data["panels"].items():
        for gap, s in row["schedules"].items():
            print(year, gap, s["reads"], s["max_distance"], s["limits"]["33"]["gaps"])
