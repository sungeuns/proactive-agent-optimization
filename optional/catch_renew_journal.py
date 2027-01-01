"""Time durable CSV replacements and fresh SQLite-backed seller sessions on a local disk."""

import hashlib
import json
import os
import platform
import sqlite3
import sys
import tempfile
import time
from pathlib import Path
from statistics import median

from tools import offerwatch_renew_journal as journal

from . import catch_renew_step as prior

data = prior.data
cal, check, keeper = data.cal, journal.check, journal.keeper
PLAN = data.PLAN.with_name("catch-renew-journal-plan.ko.md")
FILE = data.FILE.with_name("catch-renew-journal.json")
PLAN_HASH = "a471752c60cd233b85917cfc6aada968fff13339c2fbce50507d23140273ced8"
PRIOR_HASH = "5640810f631ed7600926cdbe150b3ecaa7fb98a941d8bf8bf1f14c972fdf27d0"
METHODS = {"full": keeper, "journal": journal}
FORWARD = list(METHODS)
ORDERS = [FORWARD, FORWARD[::-1], FORWARD[::-1], FORWARD]
METRICS = ["elapsed_ns", "cpu_ns", "csv_ns", "seller_ns"]


def pins():
    check(cal.digest(PLAN) == PLAN_HASH and cal.digest(data.FILE) == PRIOR_HASH)
    return [
        cal.digest(Path(path))
        for path in (
            PLAN,
            data.FILE,
            __file__,
            prior.__file__,
            data.__file__,
            journal.__file__,
            keeper.__file__,
            keeper.public.__file__,
            keeper.protocol.__file__,
            keeper.protocol.board.__file__,
            journal.step.__file__,
            journal.step.cal.__file__,
        )
    ]


def publish(csv, raw, directory):
    staging = csv.with_suffix(".next")
    with staging.open("xb") as f:
        f.write(raw)
        f.flush()
        os.fsync(f.fileno())
    staging.replace(csv)
    os.fsync(directory)


def run(method, panels, home):
    csv = home / "public.csv"
    state = home / "ledger.sqlite"
    directory = os.open(home, os.O_RDONLY | os.O_DIRECTORY)
    seller = METHODS[method]
    outputs = []
    try:
        write = 0
        start = time.perf_counter_ns()
        cpu = time.process_time_ns()
        for i, raw in enumerate(panels):
            before = time.perf_counter_ns()
            publish(csv, raw, directory)
            write += time.perf_counter_ns() - before
            if not i:
                seller.initialize(csv, state, "Demo")
            # A new Session per output prevents reuse of process-local seller state.
            outputs.append(seller.Session(csv, state, "Demo").text.encode("ascii"))
        used = time.process_time_ns() - cpu
        elapsed = time.perf_counter_ns() - start
    finally:
        os.close(directory)
    return outputs, {
        "elapsed_ns": elapsed,
        "cpu_ns": used,
        "csv_ns": write,
        "seller_ns": elapsed - write,
        "ledger_bytes": state.stat().st_size,
    }


def measure():
    sources = pins()
    check(cal.digest(data.CACHE) == prior.CACHE_HASH)
    samples = json.loads(data.CACHE.read_bytes())
    expected = json.loads(data.FILE.read_bytes())["digests"]
    history = {
        k: [raw for _, raw, _ in prior.inputs(samples[season][cc])]
        for k in prior.KEYS
        for season, cc in [k.split("-")]
    }
    result = {
        "sources": sources,
        "input": prior.CACHE_HASH,
        "python": platform.python_version(),
        "sqlite": sqlite3.sqlite_version,
        "digests": {},
        "runs": [],
    }
    for order in ORDERS:
        groups = {}
        for key, panels in history.items():
            row = {}
            reference = None
            for method in order:
                # /tmp can be a RAM mount. Publish on the workspace volume.
                with tempfile.TemporaryDirectory(dir=data.CACHE.parent) as tmp:
                    outputs, row[method] = run(method, panels, Path(tmp).resolve())
                check(len(outputs) == 49)
                check(reference is None or outputs == reference)
                digest = hashlib.sha256(b"\n".join(outputs)).hexdigest()
                check(digest == expected[key])
                result["digests"][key] = digest
                reference = outputs
            groups[key] = row
        result["runs"].append({"order": order, "groups": groups})
        print(order, totals(groups), flush=True)
    check(pins() == sources)
    return result


def totals(groups):
    return {
        method: {
            metric: sum(group[method][metric] for group in groups.values())
            for metric in METRICS
        }
        for method in METHODS
    }


def verify(doc):
    check(doc["sources"] == pins() and doc["input"] == prior.CACHE_HASH)
    check(doc["digests"] == json.loads(data.FILE.read_bytes())["digests"])
    check(set(doc["digests"]) == set(prior.KEYS))
    amounts = []
    sizes = {m: [] for m in METHODS}
    for order, item in zip(ORDERS, doc["runs"], strict=True):
        groups = item["groups"]
        check(order == item["order"] and set(groups) == set(prior.KEYS))
        for row in groups.values():
            check(set(row) == set(METHODS))
            for method, reading in row.items():
                check(set(reading) == {*METRICS, "ledger_bytes"})
                check(all(type(n) is int and n > 0 for n in reading.values()))
                check(reading["elapsed_ns"] == reading["csv_ns"] + reading["seller_ns"])
                sizes[method].append(reading["ledger_bytes"])
        amounts.append(totals(groups))
    center = {
        m: {field: median(row[m][field] for row in amounts) for field in METRICS}
        for m in METHODS
    }
    ratios = [
        row["full"]["elapsed_ns"] / row["journal"]["elapsed_ns"] for row in amounts
    ]
    return {
        "outputs_per_pass": 49 * len(prior.KEYS),
        "passes": len(amounts),
        "elapsed_ratios": [round(v, 3) for v in ratios],
        "ledger_byte_range": {m: [min(s), max(s)] for m, s in sizes.items()},
        "median_ms": {
            m: {k[:-3]: round(v / 1e6, 3) for k, v in row.items()}
            for m, row in center.items()
        },
        "ratios": {
            k[:-3]: round(center["full"][k] / center["journal"][k], 3) for k in METRICS
        },
    }


def main(args):
    if args == ["--measure"]:
        check(not FILE.exists())
        result = measure()
        verify(result)
        with FILE.open("xb") as f:
            f.write(data.encode(result) + b"\n")
    elif args == ["--replay"]:
        print(verify(measure()))
    else:
        check(not args)
    print(verify(json.loads(FILE.read_bytes())))


if __name__ == "__main__":
    main(sys.argv[1:])
