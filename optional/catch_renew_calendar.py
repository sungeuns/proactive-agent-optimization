"""Frozen price re-entry replay. No network, live carts or delivery."""

import argparse
import csv
import hashlib
import json
from collections import Counter
from datetime import datetime
from itertools import combinations
from pathlib import Path

from tools import offerwatch_renew_calendar as model

from . import store_prices as source

ROOT = source.ROOT
FILE = ROOT / "results/measured/catch-renew-calendar.json"
INPUTS = FILE.with_name("catch-renew-calendar-inputs.json")
PLAN = ROOT / "research/catch-renew-calendar-plan.ko.md"
DATA = ROOT / "artifacts/renew-calendar"
PINS = {
    PLAN: "4582289c6dcf7b9238104fb032d8e8a7eefbd48afbaa03d594306419f473258f",
    INPUTS: "2760e5737feba4b6f85836bf88f63b7318ce7aaa36fe10e7cc0c6d28c2b0189c",
}
RESULT = "331693f6dc0cb2c6a9110a0ef1ffd48ef70406fbf901a017bdea89fa525302f1"
STARTS = ("07-13", "07-20", "08-03", "08-17", "08-31", "09-21")
CLOSES = ("07-16", "07-27", "08-10", "08-20", "09-07")
MARKETS = source.MARKETS
PAIRS = tuple(combinations(range(len(STARTS)), 2))
check = model.check


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def stamp(t):
    return int(datetime.fromisoformat(t.replace("Z", "+00:00")).timestamp()) * 1000


def at(day):
    return stamp("2026-" + day + "T17:00:00Z")


def metadata():
    for p, h in PINS.items():
        check(digest(p) == h)
    files = json.loads(INPUTS.read_bytes())
    old = json.loads(source.MANIFEST.read_bytes())["files"]
    check(len(files) == 140 and files[-1]["end"] < old[0]["start"])
    check(len({f["commit"] for f in files}) == len(files))
    previous = 0
    for f in files:
        start, end = stamp(f["start"]), stamp(f["end"])
        when = datetime.fromisoformat(f["start"].replace("Z", "+00:00"))
        check(when.strftime("data/%Y-%m/%Y-%m-%d_%H%M.csv") == f["path"])
        check(previous < start < end < start + 2 * 3600000)
        previous = end
    return files


def windows(files):
    times = [(stamp(f["start"]), stamp(f["end"])) for f in files]
    cuts = [next(i for i, (t, _) in enumerate(times) if t >= at(d)) for d in STARTS]
    check(cuts[0] == 0 and cuts[-1] == len(files) - 1)
    for a, b in PAIRS:
        lo, hi = cuts[a], cuts[b]
        slots = model.schedule(
            times[lo : hi + 1], at(CLOSES[a]), at(STARTS[b]), at(STARTS[a])
        )
        yield lo, hi, slots


def read(f, audit, folder=DATA):
    path = folder / Path(f["path"]).name
    check(path.stat().st_size == f["size"] and digest(path) == f["sha256"])
    rows = {}
    with path.open(encoding="utf8", newline="") as stream:
        reader = csv.reader(stream)
        check(next(reader) == source.HEADER)
        for app, cc, cur, reg, sale, pct, free in reader:
            check(
                app.isascii()
                and app.isdecimal()
                and int(app) > 0
                and cc in source.INDEX
            )
            key = int(app) * 8 + source.INDEX[cc]
            value = 0
            if (
                free == "0"
                and cur == source.REGIONS[cc]
                and all(s.isascii() and s.isdecimal() for s in (reg, sale, pct))
            ):
                normal, unit, label = int(reg), int(sale), int(pct)
                if (
                    0 < unit <= normal
                    and label <= 100
                    and (unit < normal) == (label > 0)
                ):
                    value = model.quote(normal, unit)
            if key in rows:
                audit["repeated"] += 1
                if rows[key] != value:
                    value = 0
            if value == 0:
                audit["invalid"] += 1
            rows[key] = value
        audit["rows"] += reader.line_num - 1
    return rows


def calculate(files, spans, folder):
    starts = {a for a, b, s in spans}
    panel = {}
    audit = Counter(rows=0, invalid=0, repeated=0)
    for i, f in enumerate(files):
        rows = read(f, audit, folder)
        if i in starts:
            for key, v in rows.items():
                if v > 0 and key not in panel:
                    panel[key] = [0] * i
        for key, values in panel.items():
            values.append(rows.get(key, 0))
    regions = {}
    for region, cc in enumerate(MARKETS):
        traces = [v for key, v in panel.items() if key % 8 == region]
        regions[cc] = [
            model.evaluate((p[a : b + 1] for p in traces if p[a] > 0), slots)
            for a, b, slots in spans
        ]
    return regions, dict(audit)


def replay():
    files = metadata()
    spans = list(windows(files))
    regions, audit = calculate(files, spans, DATA)
    return {
        "source": "https://github.com/scos-lab/steamcozy-prices/tree/110aaa2de166c1a62a1256f44dd756ae51ce1b54/data",
        "scans": len(files),
        "audit": dict(audit),
        "regions": regions,
        "pairs": [
            {
                "registration": STARTS[a],
                "review": STARTS[b],
                "sale_end": CLOSES[a],
                "first": lo,
                "last": hi,
                "indices": {
                    k: [lo + p for p in pts] for k, pts in slots.items() if k != "all"
                },
            }
            for (a, b), (lo, hi, slots) in zip(PAIRS, spans, strict=True)
        ],
    }


def combine(rows):
    first = rows[0]
    if type(first) is int:
        check(all(type(n) is int and n >= 0 for n in rows))
        return sum(rows)
    check(all(row.keys() == first.keys() for row in rows))
    return {key: combine([row[key] for row in rows]) for key in first}


def passed(pairs, method):
    total = combine(pairs)
    hits = total["methods"][method]
    return bool(
        total["eligible"]
        and not hits["outside"]
        and 100 * hits["hit"] >= 95 * total["eligible"]
        and all(
            10 * p["methods"][method]["hit"] >= 9 * p["eligible"]
            for p in pairs
            if p["eligible"] >= 100
        )
    )


def report(doc):
    files = metadata()
    check(doc["scans"] == len(files) and sorted(doc["regions"]) == sorted(MARKETS))
    regions = doc["regions"]
    check(
        len(doc["pairs"]) == len(PAIRS)
        and all(len(v) == len(PAIRS) for v in regions.values())
    )
    for i, (lo, hi, slots) in enumerate(windows(files)):
        spec = doc["pairs"][i]
        check(spec["first"] == lo and spec["last"] == hi)
        check(
            spec["indices"]
            == {k: [lo + p for p in pts] for k, pts in slots.items() if k != "all"}
        )
        for group in regions.values():
            row = group[i]
            n = row["enrolled"]
            check(
                n >= row["complete"] >= row["active"] >= row["eligible"] >= row["same"]
            )
            methods = row["methods"]
            check(methods.keys() == slots.keys())
            for k, v in methods.items():
                check(
                    v["hit"] + v["missed"] == row["eligible"]
                    and v["outside"] <= row["active"] - row["eligible"]
                    and v["same"] <= min(row["same"], v["hit"])
                )
                check(
                    v["total_reads"] == v["reads"] + 2 * n
                    and v["total_batches"] == v["batches"] + 2 * ((n + 99) // 100)
                )
                if k != "stop":
                    check(
                        v["reads"] == len(slots[k]) * n
                        and v["batches"] == len(slots[k]) * ((n + 99) // 100)
                    )
            check(methods["all"]["missed"] == methods["all"]["outside"] == 0)
            check(methods["changed"]["hit"] + row["same"] == row["eligible"])
            check(
                methods["current"]["hit"] + methods["current"]["outside"]
                == row["active"]
            )
            check(methods["stop"]["reads"] <= methods["two"]["reads"])
    pairs = [combine(list(r)) for r in zip(*regions.values(), strict=True)]
    return {
        "total": combine(pairs),
        "pairs": pairs,
        "adjacent": combine(
            [p for (a, b), p in zip(PAIRS, pairs, strict=True) if b == a + 1]
        ),
        "passed": {k: passed(pairs, k) for k in ("two", "thirds", "stop")},
    }


def verify():
    check(digest(FILE) == RESULT)
    return report(json.loads(FILE.read_bytes()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    out = verify()
    if args.replay:
        check(replay() == json.loads(FILE.read_bytes()))
    print(json.dumps({"total": out["total"], "passed": out["passed"]}, sort_keys=True))
