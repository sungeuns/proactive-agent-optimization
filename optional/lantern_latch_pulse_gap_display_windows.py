"""Check rolling Band imports against raw observations, with no display evidence."""

import argparse
import hashlib
import json
import subprocess
from bisect import bisect_right
from itertools import islice

from tools import lantern_latch_pulse_gap_display_import as convert
from tools.sale_times import require

from . import lantern_latch_pulse_gap_display_kit as kit
from . import lantern_latch_pulse_gap_fit as fit

# In ascending year / final week / file (watch, prices, screen) order.
DIGEST = "a24a0dad38ba234a4e6fbf18dfa3c641befc151d502aa9ec41659dcf0ba81033"
EXPECTED = {
    "by_year": [0, 172, 166, 33, 253, 78, 39, 200],
    "unique": 256,
    "windows": 160,
    "empty": 40,
    "watches": 3200,
    "edits": 28001,
    "unresolved": 941,
    "open": 488,
    "last_week": 180,
    "sha256": DIGEST,
}
WEEK = 604800


def catalog(year):
    ref = fit.ref
    raw = ref.field.histories(
        year, ref.YEARS[year], dict.fromkeys(ref.field.SUPPORT, 0)
    )
    stations = [
        (ts, ref.rhythm.holdout.normalize(vs) if int(year) <= 2021 else vs)
        for ts, vs in islice(raw, 20)
    ]
    require(len(stations) == 20)
    return stations


def independent(stations, start, files):
    """Derive every row and crossing without the journal parser or JS engine."""
    watch, prices, screen = (s.decode("ascii").splitlines() for s in files)
    require(screen == [convert.HEADERS[2]] and len(watch) == len(stations) + 1)
    observed = {r.split(",")[0]: [] for r in watch[1:]}
    for row in prices[1:]:
        name, *items = row.split(",")
        observed[name].append(tuple(map(int, items)))
    stop = start + 5 * WEEK
    found = set()
    for i, (ts, vs) in enumerate(stations):
        alias = f"P{i:04}"
        cap = vs[0] - 20
        left = bisect_right(ts, start)
        require(left > 0)
        rows = [(1, 0, vs[left - 1], 1)]
        for j in range(left, bisect_right(ts, stop)):
            if vs[j] == vs[j - 1]:
                continue
            rows.append((len(rows) + 1, 1000 * (ts[j] - start), vs[j], 1))
            if ts[j] < stop and vs[j - 1] > cap >= vs[j]:
                found.add((i, ts[j]))
        require(rows == observed[alias])
        require(watch[i + 1] == f"{alias},{cap},{5000 * WEEK},,{len(rows)}")
    return found


def replay():
    sha = hashlib.sha256()
    out = dict.fromkeys(
        ("windows", "empty", "watches", "edits", "unresolved", "open", "last_week"), 0
    )
    out["by_year"] = []
    unique = set()
    batch = []
    truth = []
    for year in sorted(fit.ref.YEARS):
        stations = catalog(year)
        total = 0
        for w in range(4, 24):
            start = fit.csv.base.START + (w - 4) * WEEK
            args = fit.csv.inputs(stations, year, w)
            files = convert.inputs(*args)
            for item in files:
                sha.update(item)
            batch.append([s.decode("ascii") for s in files])
            events = independent(stations, start, files)
            truth.append(len(events))
            unique.update((year, i, t) for i, t in events)
            out["last_week"] += sum(t > start + 4 * WEEK for _, t in events)
            total += len(events)
            out["windows"] += 1
            out["watches"] += len(stations)
            out["edits"] += args[0]
            out["empty"] += not events
        out["by_year"].append(total)
    js = """
const grader=require(process.argv[1]);
const groups=JSON.parse(require('node:fs').readFileSync(0,'utf8'));
process.stdout.write(JSON.stringify(groups.map(x=>grader.compare(...x,420))));
"""
    results = json.loads(
        subprocess.check_output(
            ["node", "-e", js, str(kit.ENGINE)], input=json.dumps(batch).encode()
        )
    )
    for n, result in zip(truth, results, strict=True):
        require(result["episodes"] == n == result["pairs"]["unresolved"])
        require(not any(result[k] for k in ("sent", "scheduled", "may_display")))
        a, b = result["arms"]["A"], result["arms"]["B"]
        require(a == b and a["unknown"] == n == a["flags"]["gap"])
        require(a["visible"] == a["accepted"] == a["hits"] == a["failed"] == 0)
        out["unresolved"] += n
        out["open"] += a["flags"]["open"]
    return out | {"sha256": sha.hexdigest(), "unique": len(unique)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--replay", action="store_true", help="requires the eight local source archives"
    )
    args = parser.parse_args()
    if args.replay:
        actual = replay()
        print(actual)
        require(actual == EXPECTED)
    else:
        print("Reference only. Use --replay with the source archives.", EXPECTED)
