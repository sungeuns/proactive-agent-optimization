"""One UTC retail evaluation week. Local historical snapshots, never live alerts."""

import argparse
import json
import subprocess
from bisect import bisect_left
from collections import defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory

from tools import lantern_latch_pulse_gap_rhythm as helper
from tools.sale_times import require, unique

from . import patrol_hour as source

STEM = "lantern-latch-pulse-gap-retail"
PLAN = source.ROOT / "research" / f"{STEM}-plan.ko.md"
FILE = source.ROOT / "results/measured" / f"{STEM}.json"
REDUCER = Path(__file__).with_suffix(".cpp")
PLAN_SHA = "0fb8508b1459aab88910959082faf168679095957079cec5d8553f07490599a0"
BASE_SHA = "3ed7d16a140f007712770eb19f1e5895d57c24d01a4fe08829e37f285e5014e5"
CPP_SHA = "01b6c79e36916da24ab5bb014ea922a783d57839589640f980c3bdc90b8352e4"
PIN = "ff6d7b939617b52e267effffcc5697d78b630ace8fe138b3616379ebf5aca90f"
CREDIT = {
    "source": source.SOURCE,
    "archive": source.SHA,
    "member": "crawl1.txt",
    "credit": "Chen, Mislove and Wilson. An Empirical Analysis of Algorithmic Pricing on Amazon Marketplace. WWW 2016.",
    "changes": "Simulated 2014 UTC schedules on observed totals including shipping, no seller edit timestamps, individual quotes or alerts.",
}
DAY, WEEK = 86400, 604800
BUDGETS = (1, 2, 4)
LEARNED = ("public", "private")
META = "rows products anchors valid registered sellers train_pairs missing test_pairs"
CLOCK = ("train_pairs", "public_samples", "episodes")
METRICS = ("found", "within3h", "bracketed3h")
FIELDS = METRICS + tuple("complete_" + name for name in METRICS)


def compile_reducer(folder):
    """Reuse the exact first-observation parser before its old main function."""
    require(
        source.digest(source.REDUCER) == BASE_SHA and source.digest(REDUCER) == CPP_SHA
    )
    binary = Path(folder) / "retail"
    base = source.REDUCER.read_text().split("int main(", 1)[0]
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
        input=(base + REDUCER.read_text()).encode(),
        check=True,
    )
    return binary


def parse(text):
    shops = defaultdict(list)
    bins = []
    meta = None
    for line in text.splitlines():
        if line.startswith("w "):
            left, right = line[2:].split(" |")
            shop, gaps, *drops = map(int, left.split())
            require(0 <= gaps <= 168 and all(0 <= t < 2 * DAY for t in drops))
            xs = iter(map(int, right.split()))
            spans = list(zip(xs, xs, xs, xs, strict=True))
            require(
                all(
                    -3600 <= a < b <= c < d <= WEEK + 1 and 0 <= b < WEEK
                    for a, b, c, d in spans
                )
            )
            shops[shop].append((drops, gaps, spans))
        elif line.startswith("n "):
            require(meta is None)
            meta = dict(zip(META.split(), map(int, line[2:].split()), strict=True))
        else:
            require(line.startswith("c "))
            bins.append(list(map(int, line[2:].split())))
    require(meta is not None and len(shops) == meta["sellers"])
    return meta, dict(zip(CLOCK, bins, strict=True)), shops


def score(spans, ticks):
    """Intervals are open at the end. A missing hour stops the prior run."""
    arm = dict.fromkeys(FIELDS, 0)
    for complete, (prev, start, last, stop) in spans:
        t = ticks[bisect_left(ticks, start)]
        if t >= stop:
            continue
        arm["found"] += 1
        arm["within3h"] += t - start <= 10800
        arm["bracketed3h"] += t <= last and t - prev <= 10800
        if complete:
            arm["complete_found"] += 1
            arm["complete_within3h"] += t - start <= 10800
            arm["complete_bracketed3h"] += t <= last and t - prev <= 10800
    return arm


def panel(shops):
    counts = dict.fromkeys(
        [
            "catalogs",
            "complete",
            "episodes",
            "complete_episodes",
            "public_samples",
            "private_samples",
            "public_empty",
            "private_empty",
        ],
        0,
    )
    rows = {}
    for k in BUDGETS:
        rows[str(k)] = {
            "requests": 0,
            "phase_counts": {name: [0] * (24 // k) for name in LEARNED},
            "fixed": [dict.fromkeys(FIELDS, 0) for _ in range(24 // k)],
            **{name: dict.fromkeys(FIELDS, 0) for name in LEARNED},
        }
    for watches in shops.values():
        for offset in range(0, len(watches), 20):
            group = watches[offset : offset + 20]
            counts["catalogs"] += 1
            # Crossings are marked by adding DAY to the actual UTC drop second.
            samples = [t for drops, _, _ in group for t in drops]
            history = {
                "public": [t % DAY for t in samples],
                "private": [t - DAY for t in samples if t >= DAY],
            }
            for name, prior in history.items():
                counts[name + "_samples"] += len(prior)
                counts[name + "_empty"] += not prior
            choices = {
                k: {
                    name: helper.choose(prior, k)[0] // 3600
                    for name, prior in history.items()
                }
                for k in BUDGETS
            }
            spans = [(not gaps, span) for _, gaps, entries in group for span in entries]
            counts["complete"] += sum(not gaps for _, gaps, _ in group)
            counts["episodes"] += len(spans)
            counts["complete_episodes"] += sum(ok for ok, _ in spans)
            for k in BUDGETS:
                row = rows[str(k)]
                row["requests"] += 7 * k + 1
                for name, hour in choices[k].items():
                    row["phase_counts"][name][hour] += 1
                if not spans:
                    continue
                for h, fixed in enumerate(row["fixed"]):
                    ticks = (*range(h * 3600 + 1800, WEEK, DAY // k), WEEK)
                    outcome = score(spans, ticks)
                    for key, n in outcome.items():
                        fixed[key] += n
                        for name, hour in choices[k].items():
                            if hour == h:
                                row[name][key] += n
    return counts, rows


def totals(doc, k=1):
    counts = doc["counts"]
    row = doc["rows"][str(k)]
    fixed = row["fixed"]
    best = max(
        range(len(fixed)), key=lambda h: (fixed[h]["within3h"], fixed[h]["found"], -h)
    )
    arms = {}
    for name, h in (("first", 0), ("mid", 12 // k), ("hindsight", best)):
        phases = [0] * len(fixed)
        phases[h] = counts["catalogs"]
        arms[name] = fixed[h] | {"phase_counts": phases}
    for name in LEARNED:
        arms[name] = row[name] | {"phase_counts": row["phase_counts"][name]}
    return counts | {"requests": row["requests"], "arms": arms}


def measure():
    require(source.digest(PLAN) == PLAN_SHA and source.digest(source.ZIP) == source.SHA)
    with TemporaryDirectory() as tmp:
        binary = compile_reducer(tmp)
        with subprocess.Popen(
            ["tar", "--use-compress-program=pigz", "-xOf", source.ZIP, "crawl1.txt"],
            stdout=subprocess.PIPE,
        ) as data:
            out = subprocess.run(
                [binary], stdin=data.stdout, stdout=subprocess.PIPE, check=True
            )
            require(data.wait() == 0)
    meta, bins, shops = parse(out.stdout.decode("ascii"))
    counts, rows = panel(shops)
    return check(
        {
            "credit": CREDIT,
            "plan": PLAN_SHA,
            "parser": BASE_SHA,
            "reducer": CPP_SHA,
            "counts": meta | counts,
            "half_hours": bins,
            "rows": rows,
        }
    )


def check(doc):
    require(doc["credit"] == CREDIT and doc["plan"] == PLAN_SHA == source.digest(PLAN))
    require(doc["parser"] == BASE_SHA == source.digest(source.REDUCER))
    require(doc["reducer"] == CPP_SHA == source.digest(REDUCER))
    c = doc["counts"]
    require(all(type(n) is int and n >= 0 for n in c.values()))
    require(c["rows"] == 188916712 and c["products"] == 1180)
    require(c["anchors"] >= c["valid"] >= c["registered"] >= c["complete"])
    require(0 < c["sellers"] <= c["catalogs"] <= c["registered"] <= 20 * c["catalogs"])
    require(c["episodes"] >= c["complete_episodes"])
    require(504 * c["registered"] <= c["train_pairs"] <= 672 * c["registered"])
    require(c["episodes"] <= c["test_pairs"] <= 168 * c["registered"] - c["missing"])
    require(c["public_empty"] <= c["private_empty"] <= c["catalogs"])
    require(c["private_samples"] <= c["public_samples"] <= c["train_pairs"])
    for name in CLOCK:
        bins = doc["half_hours"][name]
        require(
            len(bins) == 48
            and sum(bins) == c[name]
            and all(type(n) is int and n >= 0 for n in bins)
        )
    for k in BUDGETS:
        r = doc["rows"][str(k)]
        require(
            r["requests"] == (7 * k + 1) * c["catalogs"] and len(r["fixed"]) == 24 // k
        )
        for name in LEARNED:
            phases = r["phase_counts"][name]
            require(
                len(phases) == 24 // k
                and sum(phases) == c["catalogs"]
                and phases[12 // k] >= c[name + "_empty"]
            )
        for a in r["fixed"] + [r[n] for n in LEARNED]:
            require(
                set(a) == set(FIELDS)
                and all(type(n) is int and n >= 0 for n in a.values())
            )
            for prefix in ("", "complete_"):
                require(
                    a[prefix + "bracketed3h"]
                    <= a[prefix + "within3h"]
                    <= a[prefix + "found"]
                    <= c[prefix + "episodes"]
                )
            require(all(a["complete_" + field] <= a[field] for field in METRICS))
    return doc


def canonical(doc):
    return (json.dumps(doc, indent=2, sort_keys=True) + "\n").encode()


def read():
    require(source.digest(FILE) == PIN)
    doc = json.loads(FILE.read_bytes(), object_pairs_hook=unique)
    require(canonical(doc) == FILE.read_bytes())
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
            sink.write(canonical(result))
        print(source.digest(FILE))
    else:
        result = read()
        if args.replay:
            require(measure() == result)
    print(totals(result))
