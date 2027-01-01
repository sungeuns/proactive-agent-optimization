"""Compare two existing CSV publishers with one-transaction publication, offline."""

import hashlib
import json
import os
import platform
import sqlite3
import sys
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path
from statistics import median

from tools import offerwatch_renew_atomic as atomic

from . import catch_renew_journal as csv

check, data, prior = atomic.check, csv.data, csv.prior
PLAN = csv.PLAN.with_name("catch-renew-atomic-plan.ko.md")
FILE = csv.FILE.with_name("catch-renew-atomic.json")
PLAN_HASH = "815f627c3b6f538253a61b04f6e43a04d9ff2e1e1b5b0394c5a36a37acc81ca8"
METHODS = ["full", "journal", "reopen", "atomic", "memory"]
PASSES = 3
METRICS = ("elapsed_ns", "cpu_ns")


def pins():
    check(data.cal.digest(PLAN) == PLAN_HASH)
    return csv.pins() + [
        data.cal.digest(Path(path)) for path in (PLAN, __file__, atomic.__file__)
    ]


def order(turn, stream):
    shift = (stream + 2 * turn) % len(METHODS)
    sequence = METHODS[shift:] + METHODS[:shift]
    return sequence[::-1] if turn % 2 else sequence


def put(path, index, receipt):
    """Trusted, single-writer benchmark host. Durably append a fixed-width receipt."""
    atomic._token(receipt)
    flags = os.O_APPEND | os.O_WRONLY | os.O_NOFOLLOW
    if not index:
        flags |= os.O_CREAT | os.O_EXCL
    fd = os.open(path, flags, 0o600)
    try:
        check(os.fstat(fd).st_size == index * 65)
        check(os.write(fd, receipt.encode("ascii") + b"\n") == 65)
        os.fsync(fd)
    finally:
        os.close(fd)
    if not index:
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)


def get(path, index):
    check(index > 0)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        check(os.fstat(fd).st_size == index * 65)
        last = os.pread(fd, 65, (index - 1) * 65)
        check(len(last) == 65 and last.endswith(b"\n"))
        receipt = last[:-1].decode("ascii")
        atomic._token(receipt)
        return receipt
    finally:
        os.close(fd)


def run(method, panels, blocks, home):
    if method in csv.METHODS:
        outputs, counts = csv.run(method, panels, home)
        metrics = {k: counts[k] for k in METRICS}
    else:
        check(method in METHODS)
        state, anchor = home / "ledger.sqlite", home / "receipts"
        outputs = []
        start = time.perf_counter_ns()
        cpu = time.process_time_ns()
        with ExitStack() as stack:
            item = atomic.initialize(state, "Demo", panels[0])
            if method != "memory":
                put(anchor, 0, item.receipt)
            outputs.append(item.packet)
            if method != "reopen":
                live = stack.enter_context(atomic.Seller(state, "Demo"))
            for i, block in enumerate(blocks, 1):
                receipt = item.receipt if method == "memory" else get(anchor, i)
                if method == "reopen":
                    with atomic.Seller(state, "Demo") as seller:
                        item = seller.append(block, receipt)
                else:
                    item = live.append(block, receipt)
                if method != "memory":
                    put(anchor, i, item.receipt)
                outputs.append(item.packet)
        used = time.process_time_ns() - cpu
        metrics = {"elapsed_ns": time.perf_counter_ns() - start, "cpu_ns": used}
        # Audit every final history after the timing window.
        receipt = item.receipt if method == "memory" else get(anchor, len(outputs))
        with atomic.Seller(state, "Demo") as seller:
            check(
                seller.history(receipt) == panels[-1]
                and seller.read(receipt) == outputs[-1]
            )
    metrics["files_bytes"] = sum(p.stat().st_size for p in home.iterdir())
    return outputs, metrics


def totals(groups):
    return {
        m: {k: sum(g["measurements"][m][k] for g in groups.values()) for k in METRICS}
        for m in METHODS
    }


def measure():
    sources = pins()
    check(data.cal.digest(data.CACHE) == prior.CACHE_HASH)
    samples = json.loads(data.CACHE.read_bytes())
    expected = json.loads(data.FILE.read_bytes())["digests"]
    all_frames = {}
    for name in prior.KEYS:
        season, cc = name.split("-")
        frames = prior.inputs(samples[season][cc])
        all_frames[name] = ([f[1] for f in frames], [f[2] for f in frames[1:]])
    result = {
        "sources": sources,
        "input": prior.CACHE_HASH,
        "python": platform.python_version(),
        "sqlite": sqlite3.sqlite_version,
        "digests": {},
        "runs": [],
    }
    for turn in range(PASSES):
        groups = {}
        for i, (name, (panels, blocks)) in enumerate(all_frames.items()):
            sequence = order(turn, i)
            bench = {}
            reference = None
            for method in sequence:
                with tempfile.TemporaryDirectory(dir=data.CACHE.parent) as tmp:
                    outputs, bench[method] = run(
                        method, panels, blocks, Path(tmp).resolve()
                    )
                check(
                    len(outputs) == 49 and (reference is None or outputs == reference)
                )
                digest = hashlib.sha256(b"\n".join(outputs)).hexdigest()
                check(digest == expected[name])
                result["digests"][name] = digest
                reference = outputs
            groups[name] = {"order": sequence, "measurements": bench}
        print(turn + 1, totals(groups), flush=True)
        result["runs"].append(groups)
    check(pins() == sources)
    return result


def verify(doc):
    check(doc["sources"] == pins() and doc["input"] == prior.CACHE_HASH)
    check(doc["digests"] == json.loads(data.FILE.read_bytes())["digests"])
    check(len(doc["runs"]) == PASSES)
    sizes = {m: [] for m in METHODS}
    amounts = []
    for turn, groups in enumerate(doc["runs"]):
        check(set(groups) == set(prior.KEYS))
        for i, name in enumerate(prior.KEYS):
            group = groups[name]
            check(group["order"] == order(turn, i))
            row = group["measurements"]
            check(set(row) == set(METHODS))
            for method, values in row.items():
                check(set(values) == {*METRICS, "files_bytes"})
                check(all(type(v) is int and v > 0 for v in values.values()))
                sizes[method].append(values["files_bytes"])
            for method in ("atomic", "reopen"):
                check(row[method]["files_bytes"] > 49 * 65)
        amounts.append(totals(groups))
    center = {
        m: [median(row[m][k] for row in amounts) for k in METRICS] for m in METHODS
    }
    return {
        "outputs_per_pass": 49 * len(prior.KEYS),
        "passes": PASSES,
        "journal_over_atomic_by_pass": [
            round(r["journal"]["elapsed_ns"] / r["atomic"]["elapsed_ns"], 3)
            for r in amounts
        ],
        "final_bytes": {m: [min(v), max(v)] for m, v in sizes.items()},
        "median_ms": {
            m: [round(n / 1e6, 3) for n in vals] for m, vals in center.items()
        },
        "journal_over_method": {
            m: [round(x / y, 3) for x, y in zip(center["journal"], v, strict=True)]
            for m, v in center.items()
        },
        "full_over_atomic": round(center["full"][0] / center["atomic"][0], 3),
    }


def main(args):
    if args == ["--measure"]:
        check(not FILE.exists())
        doc = measure()
        verify(doc)
        with FILE.open("xb") as f:
            f.write(data.encode(doc) + b"\n")
    elif args == ["--replay"]:
        print(verify(measure()))
    else:
        check(not args)
    print(verify(json.loads(FILE.read_bytes())))


if __name__ == "__main__":
    main(sys.argv[1:])
