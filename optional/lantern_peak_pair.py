"""Count starts identified by losslessly ordered strict price-drop signals."""

import argparse
import gzip
import hashlib
import json
from collections import Counter, defaultdict
from itertools import groupby, pairwise

from . import lantern_peak_panel as peak

OUT = peak.OUT.with_name("lantern-peak-pair.json")
MEASURED = OUT.parent / "measured" / "lantern-peak.json"
PIN = "6e546d16bb434573dbd40f5eb0e55363d2d946e0ba59fe7ce1b194d9d42b9000"


def require(ok):
    if not ok:
        raise ValueError("inconsistent price-drop control")


def count(values, cap):
    last = values[0]
    c = Counter(tracks=1, steps=len(values) - 1)
    for old, new in pairwise(values):
        if old <= new:
            continue
        c["drops"] += 1
        if new <= cap:
            reason = (
                "previous_outside"
                if last > cap
                else "at_cap"
                if new == cap
                else "uncertain"
            )
            c[reason + ("_start" if old > cap else "_repeat")] += 1
        last = new
    starts = sum(active for active, _ in groupby(values, key=lambda v: v <= cap)) - int(
        values[0] <= cap
    )
    require(starts == sum(v for k, v in c.items() if k.endswith("_start")))
    return c


def summarize(c):
    a, b, cross, repeat = [
        c.get(k, 0)
        for k in (
            "previous_outside_start",
            "at_cap_start",
            "uncertain_start",
            "uncertain_repeat",
        )
    ]
    require(not c.get("previous_outside_repeat") and not c.get("at_cap_repeat"))
    entries = a + b + cross
    require(entries + repeat <= c["drops"] <= c["steps"])
    return {
        "tracks": c["tracks"],
        "steps": c["steps"],
        "drops": c["drops"],
        "entries": entries,
        "previous": a,
        "proven": a + b,
        "at_cap": b,
        "ambiguous_new": cross,
        "ambiguous_repeat": repeat,
        "every": entries + repeat,
        "pair": entries,
    }


def analyze(rows, run):
    start, end = map(peak.prior.day_number, peak.patrol.WINDOWS[int(run)])
    out = {"5": Counter(), "0": Counter()}
    for _, days in peak.prior.products(rows):
        timelines = defaultdict(dict)
        for day, (_, offers, _) in days.items():
            if start <= day <= end:
                for seller, record in offers.items():
                    if not isinstance(record, str):
                        timelines[seller][day] = record
        for timeline in timelines.values():
            left = min(timeline)
            if not all(
                d in timeline and timeline[d][2:] == timeline[left][2:]
                for d in range(left, left + 22)
            ):
                continue
            values = [sum(timeline[d][:2]) for d in range(left, left + 22)]
            for cut, counter in out.items():
                counter.update(count(values, values[0] * (100 - int(cut)) // 100))
    return out


def replay(path):
    with gzip.open(path, "rb") as f:
        require(
            hashlib.file_digest(f, "sha256").hexdigest()
            == peak.prior.verify()["source"]["daily_sha256"]
        )
    with gzip.open(path, "rb") as f:
        lines = (line.rstrip(b"\n").split(b"\t") for line in f)
        return {
            key.decode(): analyze(rows, key.decode())
            for key, rows in groupby(lines, key=lambda row: row[0])
            if key != b"#"
        }


def package(source):
    data = peak.verify()
    require(set(source) == {"1", "2"})
    results = {}
    for run, group in source.items():
        require(set(group) == {"5", "0"})
        results[run] = {}
        for cut, c in group.items():
            row = summarize(c)
            original = data["results"][run]["21"]["schedules"]["1"][cut]
            require(
                row["entries"] == original["started"]
                and row["tracks"] == original["tracks"]
                and row["steps"] == original["visits"]
            )
            results[run][cut] = row
        require(results[run]["0"]["drops"] == results[run]["5"]["drops"])
    trial = json.loads(MEASURED.read_bytes())["case"]["reads"]
    values = [
        int(step["truth"][1]["after"]["totals"]["total_price"])
        for read in trial
        for step in read["steps"]
    ]
    require(
        values
        == [
            step["change"][1]["rule"]["fee"] + step["change"][1]["unit"]
            for read in trial
            for step in read["steps"]
        ]
    )
    measured = summarize(count(values, 100000))
    require(len(values) == 82 and measured["entries"] == 19)
    return {"source": source, "results": results, "trial": measured, "panel": peak.PIN}


def verify(raw=False):
    require(peak.patrol.digest(OUT) == PIN)
    stored = json.loads(OUT.read_bytes())
    out = package(replay(peak.patrol.CACHE) if raw else stored["source"])
    require(peak.prior.canonical(out) == OUT.read_bytes())
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    out = verify(args.replay)
    print(out["results"], out["trial"])
