"""Evaluate private cursor checks against rolling three-hour price summaries."""

import argparse
import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_window_witness as baseline

ref, source, rates = baseline.ref, baseline.source, baseline.prior.RATES
STEM = "lantern-latch-pulse-gap-window-overlap"
PLAN = baseline.PLAN.with_name(STEM + "-plan.ko.md")
CPP = Path(__file__).with_suffix(".cpp")
FILE = baseline.FILE.with_name(STEM + ".json")
CPP_SHA = "1ecc9f1ae3e7e847fe1bbe93cc4c51ee0ee2362d9ed6d703817666a44b74ea8c"
PLAN_SHA = "49f98971ebad25de062f084698056543dbafd70683cfcec9672f1b7f4183074c"
PIN = "aba310dc89cf8efa933def7236fef00205ffc9eab982eaf2f2fda6f50677405a"
GAPS = ("3600", "1800", "900")
HISTORY = ("raw", "suffix", "rises")
LENGTH = ("0", "1", "2", "3", "4", "5+")
LIMITS = range(1, 5)
ARMS = (
    "current",
    "rolling",
    "gated",
    "suffix",
    "rises",
    "exact",
    *(side + str(n) for side in ("old", "new") for n in LIMITS),
)
FIELDS = (
    "attempts",
    "duplicates",
    "unique",
    "strict",
    "stable",
    "hidden",
    "hidden_strict",
)


def meta():
    require(source.digest(CPP) == CPP_SHA and source.digest(PLAN) == PLAN_SHA)
    require(source.digest(source.REDUCER) == ref.PARSER_SHA)
    return {
        "parser": ref.PARSER_SHA,
        "source": source.SHA,
        "plan": PLAN_SHA,
        "cpp": CPP_SHA,
        "reference": baseline.PIN,
        "credit": dict(
            ref.CREDIT,
            changes="Simulated repeated daily watches with overlapping observations. Aggregate prices only. No users, carts, or notifications.",
        ),
    }


def compile_reducer(tmp):
    meta()
    exe = Path(tmp) / "overlap"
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


def truncated(bins):
    return {
        str(k): sum(min(k, n) * bins[key] for n, key in enumerate(LENGTH))
        for k in LIMITS
    }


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
                "history": {},
                "caps": {},
            }
            for name in HISTORY:
                s["history"][name] = h = {
                    "pairs": next(values),
                    "maximum": next(values),
                }
                h["bins"] = {key: next(values) for key in LENGTH}
                h["truncated"] = truncated(h["bins"])
            for rate in rates:
                s["caps"][rate] = r = {"entries": next(values), "arms": {}}
                for arm in ARMS:
                    r["arms"][arm] = {k: next(values) for k in FIELDS}
            require(next(values, None) is None)
    require(next(lines, None) is None)
    return panels


def count(x):
    require(type(x) is int and x >= 0)


def validate_cost(h, reads):
    require(set(h) == {"pairs", "maximum", "bins", "truncated"})
    bins = h["bins"]
    require(set(bins) == set(LENGTH))
    for n in (h["pairs"], h["maximum"], *bins.values(), *h["truncated"].values()):
        count(n)
    require(sum(bins.values()) == reads)
    require(h["truncated"] == truncated(bins))
    require(
        min(5, h["maximum"])
        == max((i for i, k in enumerate(LENGTH) if bins[k]), default=0)
    )
    small = sum(n * bins[k] for n, k in enumerate(LENGTH[:-1]))
    tail = bins["5+"]
    lower = small + 5 * tail + (h["maximum"] - 5 if tail else 0)
    require(lower <= h["pairs"] <= small + h["maximum"] * tail)


def subset(a, b):
    return all(a[k] <= b[k] for k in FIELDS if k not in ("duplicates", "attempts"))


def validate_score(s):
    require(set(s) == {"entries", "arms"})
    count(s["entries"])
    arms = s["arms"]
    require(set(arms) == set(ARMS))
    truth = arms["exact"]
    for name, a in arms.items():
        require(set(a) == set(FIELDS))
        for x in a.values():
            count(x)
        require(a["attempts"] == a["duplicates"] + a["unique"])
        require(s["entries"] >= a["unique"] >= a["strict"] >= a["stable"])
        require(a["unique"] >= a["hidden"] >= a["hidden_strict"] <= a["strict"])
        require(a["unique"] - a["hidden"] >= a["strict"] - a["hidden_strict"])
        require(subset(arms["current"], a) and subset(a, truth))
        if name != "rolling":
            require(a["duplicates"] == 0)
        # If p fell outside the 3h window, the device's prior price is
        # insufficient. A newest-only cap may drop the true rolling maximum.
        if name != "current" and not name.startswith("new"):
            require(a["unique"] - a["hidden"] == truth["unique"] - truth["hidden"])
            require(
                a["strict"] - a["hidden_strict"]
                == truth["strict"] - truth["hidden_strict"]
            )
    require(not arms["current"]["hidden"])
    require(arms["suffix"] == arms["rises"] == truth and subset(truth, arms["rolling"]))
    require(arms["gated"] == arms["old1"])
    for side in ("old", "new"):
        for n in range(1, 4):
            require(subset(arms[side + str(n)], arms[side + str(n + 1)]))


def validate(s):
    require(set(s) == {"reads", "history", "caps"})
    count(s["reads"])
    h = s["history"]
    require(set(h) == set(HISTORY))
    for row in h.values():
        validate_cost(row, s["reads"])
    for k in ("pairs", "maximum"):
        require(h["raw"][k] >= h["suffix"][k] >= h["rises"][k])
    for k in map(str, LIMITS):
        require(
            h["raw"]["truncated"][k]
            >= h["suffix"]["truncated"][k]
            >= h["rises"]["truncated"][k]
        )
    require(set(s["caps"]) == set(rates))
    for cap in s["caps"].values():
        validate_score(cap)
        a = cap["arms"]
        require(a["rolling"]["attempts"] <= s["reads"] - h["suffix"]["bins"]["0"])
        for n in LIMITS:
            if n >= h["suffix"]["maximum"]:
                require(a["old" + str(n)] == a["new" + str(n)] == a["exact"])


def check(doc):
    expected = meta()
    require(
        set(doc) == {*expected, "panels"}
        and all(doc[k] == v for k, v in expected.items())
    )
    base = baseline.read()["panels"]
    require(set(doc["panels"]) == set(ref.YEARS))
    for year, row in doc["panels"].items():
        old = base[year]
        require(set(row) == {*ref.FIELDS[:10], "schedules"})
        for k in ref.FIELDS[:10]:
            count(row[k])
            require(row[k] == old[k])
        schedules = row["schedules"]
        require(set(schedules) == set(GAPS))
        require(
            schedules["3600"]["reads"]
            <= schedules["1800"]["reads"]
            <= schedules["900"]["reads"]
            <= row["adjacent"]
        )
        for gap, s in schedules.items():
            validate(s)
            for rate, d in s["caps"].items():
                reference = old["schedules"]["3600"][rate]
                require(d["entries"] == reference["entries"])
                if gap == "3600":
                    require(s["reads"] == reference["reads"])
                    for a, b in (("current", "ends"), ("exact", "all")):
                        target = reference[b]["proven"]
                        actual = d["arms"][a]
                        require(
                            all(
                                actual[k] == v for k, v in target.items() if k != "late"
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
    for year, record in data["panels"].items():
        for gap in GAPS:
            s = record["schedules"][gap]
            a = s["caps"]["95"]["arms"]
            print(year, gap, s["reads"], a["rolling"]["duplicates"], a["exact"])
