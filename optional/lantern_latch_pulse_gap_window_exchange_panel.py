"""Cross-read synthetic weekly catalogs driven by two French diesel panels.

Keep milli-euro amounts unchanged for the KRW integer fixture. Only their
variation matters here. No local store, exchange rate or delivery fee is inferred.
"""

import argparse
import gzip
import hashlib
import json
import os
import subprocess
from bisect import bisect_right
from concurrent.futures import ProcessPoolExecutor
from itertools import islice
from multiprocessing import get_context
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_window_recheck_trace as trace

w, pulse, source = trace.w, trace.pulse, trace.p
canonical = trace.pair.base.canonical
STEM = source.field.STEM + "-window-exchange-panel"
PLAN = trace.PLAN.with_name(STEM + "-plan.ko.md")
FILE = trace.FILE.with_name(STEM + ".json")
KIT = PLAN.parents[1] / "examples" / "resume"
PLAN_SHA = "51a4d881dfefdc2b1a6b3383d2bfa3d18b77e1800e802187df8fe8207a112c62"
PIN = "850199950e933816b6cc5291bc82f89edac71ac4a1064c54c6dc152aedd53d72"
YEARS = ("2024", "2025")
WEEKS = range(4, 24)
WIDTH, SIZE = 10, 100
GROUPS = SIZE // WIDTH
STEP = 10800000
SPAN = 604800000
MODES = ("change", "periodic")
KINDS = ("current", "history", "summary")
FIELDS = (
    "packets",
    "seller_equal",
    "agent_equal",
    "pending",
    "empty",
    "expired",
    "with_edits",
    "edits_in_windows",
    "gzip_smaller",
    "gzip_larger",
    "gzip_equal",
    *(name + suffix for name in KINDS for suffix in ("_bytes", "_gzip")),
)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def meta():
    require(sha(PLAN.read_bytes()) == PLAN_SHA)
    credit = {k: source.CREDIT[k] for k in ("author", "source", "license")}
    credit["archives"] = {year: source.CREDIT["archives"][year] for year in YEARS}
    credit["changes"] = (
        "First 100 selected diesel series per year. Synthetic catalogs, price units "
        "and clocks. Independent first observations. No real users or deliveries."
    )
    return {
        "plan": PLAN_SHA,
        "credit": credit,
        "implementations": {
            path.name: sha(path.read_bytes())
            for path in (KIT / "seller.go", KIT / "agent.cjs", Path(w.__file__))
        },
    }


def decisions(path, sku, cap, at, firm):
    """Replay one private cap forward, with no use of serialized intervals."""
    price = path[0][1]
    origin = None
    for stamp, amount in path[1:]:
        if stamp > at:
            break
        if amount > cap:
            origin = None
        elif price > cap:
            origin = stamp
        price = amount
    if origin is None or origin <= at - STEP:
        return {"status": "empty", "pending": None}
    until = min(firm, origin + STEP)
    if at + 3630 >= until:
        return {"status": "expired", "pending": None}
    return {
        "status": "pending",
        "pending": {
            "sku": sku,
            "total": price,
            "origin": origin,
            "at": at,
            "until": until,
        },
    }


def compare_sizes(counts, packet, paths, group, at):
    doc = pulse.parse(packet)
    current, history = [], []
    changes = 0
    for row, index in zip(doc["rows"], group, strict=True):
        name = trace.sku(index)
        path = paths[index]
        opening = path[0][1]
        recent = []
        for stamp, price in path[1:]:
            if stamp > at:
                break
            if stamp <= at - STEP:
                opening = price
            else:
                recent.append([stamp, price])
        total = recent[-1][1] if recent else opening
        require(row[:2] == [name, total])
        current.append([name, total])
        history.append([name, opening, recent])
        changes += len(recent)
    counts["with_edits"] += bool(changes)
    counts["edits_in_windows"] += changes
    compressed = {}
    for name, raw in (
        ("current", pulse.encode(dict(doc, rows=current))),
        ("history", pulse.encode(dict(doc, rows=history))),
        ("summary", packet),
    ):
        compressed[name] = len(gzip.compress(raw, compresslevel=6, mtime=0))
        counts[name + "_bytes"] += len(raw)
        counts[name + "_gzip"] += compressed[name]
    diff = compressed["summary"] - compressed["history"]
    counts["gzip_smaller"] += diff < 0
    counts["gzip_larger"] += diff > 0
    counts["gzip_equal"] += diff == 0


def harness(command, inputs):
    out = subprocess.run(
        command, input=b"".join(inputs), stdout=subprocess.PIPE, check=True, timeout=120
    ).stdout
    require(out.endswith(b"\n"))
    return out[:-1].split(b"\n")


def week(job, reader=None):
    seller, number, start, anchors, opening, edits = job
    epoch = 1735689600000 + 1000 * start
    sale = epoch + SPAN
    items = {trace.sku(i): (v - 22, v - 18) for i, v in enumerate(anchors)}
    catalog = [[key, *pair] for key, pair in items.items()]
    paths = [[(epoch, v)] for v in opening]
    ledger = [[trace.sku(i), 0, v] for i, v in enumerate(opening)]
    events = {}
    applied = []
    for t, i, old, new in edits:
        offset = t * 1000 + 5000
        if offset >= SPAN:
            continue
        require(paths[i][-1][1] == old and old != new)
        paths[i].append((epoch + offset, new))
        applied.append(offset)
        ledger.append([trace.sku(i), offset, new])
        events.setdefault((offset, i // WIDTH), i)
    calls, checks = [], []
    counts = {mode: dict.fromkeys(FIELDS, 0) for mode in MODES}
    regular = {
        (slot * STEP, g): g * WIDTH + slot % WIDTH
        for slot in range(SPAN // STEP)
        for g in range(GROUPS)
    }
    for mode, schedule in (("change", events), ("periodic", regular)):
        for (offset, scope), i in sorted(schedule.items()):
            group = range(scope * WIDTH, (scope + 1) * WIDTH)
            at = epoch + offset
            firm = min(sale, at + 5000)
            for j in group:
                for stamp, _ in paths[j]:
                    if stamp > at:
                        firm = min(firm, stamp)
                        break
            meta = {
                "series": trace.SERIES,
                "epoch": epoch,
                "width": WIDTH,
                "scope": scope,
                "catalog": catalog,
            }
            public = ledger[: SIZE + bisect_right(applied, offset)]
            calls.append(
                canonical(dict(meta, at=at, sale=sale, firm=firm, ledger=public))
            )
            packet = w.snapshot(
                trace.SERIES,
                epoch,
                items,
                trace.ledger(opening, edits, offset),
                WIDTH,
                scope,
                at,
                firm,
                sale,
            )
            stats = counts[mode]
            stats["packets"] += 1
            compare_sizes(stats, packet, paths, group, at)
            sku, cap = trace.sku(i), anchors[i] - 20
            request = dict(
                meta,
                start=epoch,
                stop=sale,
                now=at,
                prior=None,
                pin=sha(packet),
                sku=sku,
                cap=cap,
            )
            checks.append(
                (stats, packet, request, decisions(paths[i], sku, cap, at, firm))
            )
    private = []
    for raw, (stats, packet, request, _) in zip(
        harness([seller], calls), checks, strict=True
    ):
        require(raw == packet)
        stats["seller_equal"] += 1
        private.append(canonical(dict(request, packet=raw.decode("ascii"))))
    results = harness(reader or ["node", KIT / "agent.cjs"], private)
    for raw, (stats, _, _, expected) in zip(results, checks, strict=True):
        actual = json.loads(raw, object_pairs_hook=unique)
        require(pulse.encode(actual) == pulse.encode(expected))
        stats["agent_equal"] += 1
        stats[actual["status"]] += 1
    return str(number), dict(counts, applied=len(applied))


def jobs(seller, year):
    series = list(islice(source.series("diesel", year), SIZE))
    require(len(series) == SIZE)
    anchors = [v[0] for _, v in series]
    for number in WEEKS:
        start = source.field.base.START + number * source.WEEK
        opening = [v[bisect_right(ts, start) - 1] for ts, v in series]
        edits = source.prior.grid.band.events(series, number)
        yield seller, number, start, anchors, opening, edits


def measure():
    data = meta() | {"years": {}}
    with TemporaryDirectory() as folder:
        seller = Path(folder) / "seller"
        env = dict(
            os.environ,
            GOCACHE=str(Path(folder) / "cache"),
            GOENV="off",
            GOPROXY="off",
            GOTOOLCHAIN="local",
            GOTELEMETRY="off",
        )
        subprocess.run(
            ["go", "build", "-o", seller, KIT / "seller.go"],
            check=True,
            env=env,
            timeout=240,
        )
        with ProcessPoolExecutor(
            max_workers=4, mp_context=get_context("spawn")
        ) as pool:
            for year in YEARS:
                data["years"][year] = dict(pool.map(week, jobs(seller, year)))
    return check(data)


def totals(doc):
    rows = [row for panel in doc["years"].values() for row in panel.values()]
    return {"applied": sum(r["applied"] for r in rows)} | {
        mode: {key: sum(r[mode][key] for r in rows) for key in FIELDS} for mode in MODES
    }


def check(doc):
    expected = meta()
    require(
        set(doc) == {*expected, "years"}
        and all(doc[k] == v for k, v in expected.items())
    )
    require(set(doc["years"]) == set(YEARS))
    for panel in doc["years"].values():
        require(set(panel) == set(map(str, WEEKS)))
        for row in panel.values():
            require(set(row) == {*MODES, "applied"} and type(row["applied"]) is int)
            require(row["applied"] >= row["change"]["packets"])
            require(row["periodic"]["packets"] == GROUPS * (SPAN // STEP))
            require(row["change"]["packets"] == row["change"]["with_edits"])
            for mode in MODES:
                r = row[mode]
                require(
                    set(r) == set(FIELDS)
                    and all(type(n) is int and n >= 0 for n in r.values())
                )
                n = r["packets"]
                require(n == r["seller_equal"] == r["agent_equal"])
                require(n == r["pending"] + r["expired"] + r["empty"])
                require(n == r["gzip_smaller"] + r["gzip_larger"] + r["gzip_equal"])
                require(r["pending"] + r["expired"] <= r["with_edits"] <= n)
                require(r["edits_in_windows"] >= r["with_edits"])
                for name in KINDS:
                    require(r[name + "_bytes"] >= n and r[name + "_gzip"] >= n)
    return doc


def read():
    raw = FILE.read_bytes()
    require(sha(raw) == PIN)
    data = json.loads(raw, object_pairs_hook=unique)
    require(canonical(data) == raw)
    return check(data)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    action = cli.add_mutually_exclusive_group()
    action.add_argument("--measure", action="store_true")
    action.add_argument("--replay", action="store_true")
    args = cli.parse_args()
    if args.measure:
        doc = measure()
        raw = canonical(doc)
        with FILE.open("xb") as stream:
            stream.write(raw)
        print(sha(raw))
    else:
        doc = read()
        if args.replay:
            require(doc == measure())
    print(json.dumps(totals(doc), sort_keys=True))
