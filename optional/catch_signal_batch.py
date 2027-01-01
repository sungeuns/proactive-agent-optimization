"""Measure building one public archive from saved inputs, versus every live post."""

import ast
import fcntl
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from tools import lantern_latch_pulse_gap_window_overlap_run as contract
from tools import offerwatch_catch_signal as signal
from tools.sale_times import unique

from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

PLAN = ROOT / "research/catch-signal-batch-plan.ko.md"
PLAN_SHA = "b76870d6333ce8715c528ece69abfa390ad28dbd0ccb4b110c79babd41349652"
FILE = ROOT / "results/measured/catch-signal-batch.json"
SERIES = "Archive"
START = 1700000000
SIZES = (2, 128, 2000)
COUNTS = (2, 16, 64, 168)
KINDS = ("single", "all")
seller, wake = signal.seller, signal.wake


def sources():
    need(digest(PLAN.read_bytes()) == PLAN_SHA)
    collector, _ = Path(__file__).read_bytes().split(b"\n# OFFLINE AUDIT\n")
    # Unrelated CLI edits can move this definition during a long collection.
    # Always find it by name in the same source snapshot that we hash.
    text = Path(signal.__file__).read_text(encoding="utf-8")
    (definition,) = [
        node
        for node in ast.parse(text).body
        if isinstance(node, ast.FunctionDef) and node.name == "assemble"
    ]
    need(not definition.decorator_list)
    operation = ast.get_source_segment(text, definition) + "\n"
    return {
        "plan": PLAN_SHA,
        "collector": digest(collector),
        "assemble": digest(operation.encode()),
        **{
            module.__name__: digest(Path(module.__file__).read_bytes())
            for module in (
                seller,
                seller.feed,
                seller.pages,
                wake,
                wake.source,
                wake.ring,
                wake.ring.follow,
                contract,
            )
        },
    }


def inputs(size, kind, count):
    """Synthetic UTC snapshots and a separate Pages encoder from the known schedule."""
    need(size in SIZES and kind in KINDS and 2 <= count <= 168)
    for tick in range(count):
        at = START + 3600 * tick
        stamp = datetime.fromtimestamp(at, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        rows = []
        edits = []
        for i in range(size):
            sku = f"SKU{i:04}"
            updates = tick if kind == "all" else (tick + size - 1 - i) // size
            extra = 37 * i % 1000
            raised = updates % 2
            unit = 95000 + extra + (3000 if i % 2 == 0 and raised else 0)
            fee = 7000 if i % 2 and raised else 4000
            rows.append(f"{sku},WC-{i + 1},{unit} KRW,KR:::{fee} KRW,in_stock,{stamp}")
            if not tick or kind == "all" or i == (tick - 1) % size:
                edits.append([sku, 99000 + extra + 3000 * raised])
        if tick % 2:
            rows.reverse()
        sheet = (
            "id,mpn,price,shipping,availability,observed_at\n" + "\n".join(rows) + "\n"
        ).encode("ascii")
        page = canonical(
            ["OfferWatch-Pages-1", SERIES, at - 3600 if tick else 0, at, [[at, edits]]]
        )
        yield sheet, page


def fixture(size, kind, count, folder=None):
    pages = bytearray()
    sha = hashlib.sha256()
    index = []
    for n, (sheet, page) in enumerate(inputs(size, kind, count), 1):
        if folder:
            (folder / f"{n}.csv").write_bytes(sheet)
        pages.extend(page)
        sha.update(page)
        index.append([len(sheet), digest(sheet), len(pages), sha.hexdigest()])
    return bytes(pages), index


class Stopwatch:
    """Wait only between operations. Keep every real filesystem barrier."""

    def __init__(self, reserve):
        self.reserve = reserve
        self.wait_ns = 0
        self.real = os.fsync
        self.spent = 0
        self.calls = 0

    def ready(self, seconds):
        while self.reserve:
            phase = time.time() % 300
            if 48 <= phase <= 228 - seconds:
                return
            begin = time.perf_counter_ns()
            time.sleep((48 - phase) % 300)
            self.wait_ns += time.perf_counter_ns() - begin

    def barrier(self, fd):
        start = time.perf_counter_ns()
        self.real(fd)
        self.spent += time.perf_counter_ns() - start
        self.calls += 1

    def measure(self, seconds, fn, *args):
        self.ready(seconds)
        self.spent = self.calls = 0
        start = time.perf_counter_ns()
        cpu = time.process_time_ns()
        result = fn(*args)
        cpu = time.process_time_ns() - cpu
        elapsed = time.perf_counter_ns() - start
        return result, [elapsed, cpu, self.spent, self.calls]


def post(path, source):
    return seller.publish(SERIES, path, wake.source.load(source))


def install(path, raw):
    fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        seller.install(fd, path, b"", raw)
    finally:
        os.close(fd)


def live(path, inputs, expected, index, timer, size):
    rows = []
    for tick, (source, (_, csv_sha, length, stamp)) in enumerate(
        zip(inputs, index, strict=True)
    ):
        receipt, elapsed = timer.measure(10, post, path, source)
        end = START + tick * 3600
        exact(
            receipt,
            {
                "bytes": length,
                "end": end,
                "status": "posted",
                "sha256": stamp,
                "units": size,
            },
        )
        raw = path.read_bytes()
        need(raw == expected[:length])
        record = path.with_name("." + path.name + ".origin").read_bytes()
        marker = wake.decode(record)
        prior = index[tick - 1][3] if tick else digest(b"")
        exact(marker[4:], [prior, stamp, end, csv_sha])
        rows.append([len(raw), digest(raw), len(record), elapsed])
    return rows


def exports(path, inputs, counts, expected, index, timer):
    rows = []
    for n in counts:
        guard = min(50, 4 + 2 * (n * index[0][0] // 1_000_000))
        raw, build = timer.measure(guard, signal.assemble, SERIES, inputs[:n])
        length, stamp = index[n - 1][2:]
        need(raw == expected[:length] and digest(raw) == stamp)
        destination = path / f"public-{n}.jsonl"
        _, save = timer.measure(5, install, destination, raw)
        stored = destination.read_bytes()
        need(stored == raw)
        rows.append([n, len(stored), digest(stored), build, save])
    return rows


def sample(size, kind, counts, timer):
    timer.ready(10)
    with tempfile.TemporaryDirectory(dir="/tmp") as folder:
        root = Path(folder).resolve()
        raw, index = fixture(size, kind, counts[-1], root)
        paths = [root / f"{n}.csv" for n in range(1, counts[-1] + 1)]
        trials = []
        for order in ("live_first", "batch_first"):
            dest = root / order
            dest.mkdir()
            group = {"order": order}
            if order == "live_first":
                group["live"] = live(
                    dest / "posts.jsonl", paths, raw, index, timer, size
                )
                group["batch"] = exports(dest, paths, counts, raw, index, timer)
            else:
                group["batch"] = exports(
                    dest, paths, reversed(counts), raw, index, timer
                )
                group["live"] = live(
                    dest / "posts.jsonl", paths, raw, index, timer, size
                )
            trials.append(group)
            print(size, kind, order, "verified", file=sys.stderr, flush=True)
    return {"size": size, "kind": kind, "inputs": index, "trials": trials}


def measure(reserve=False):
    initial = sources()
    timer = Stopwatch(reserve)
    fs = subprocess.check_output(["stat", "-f", "-c", "%T", "/tmp"], text=True).strip()
    with patch.object(os, "fsync", timer.barrier):
        matrix = [sample(size, kind, COUNTS, timer) for size in SIZES for kind in KINDS]
    exact(sources(), initial)
    return {
        "sources": initial,
        "matrix": matrix,
        "runtime": {
            "filesystem": fs,
            "python": list(sys.version_info[:3]),
            "nice": os.getpriority(os.PRIO_PROCESS, 0),
            "excluded_wait_ns": timer.wait_ns,
        },
    }


if __name__ == "__main__" and sys.argv[1:] == ["--measure"]:
    need(FILE.resolve() == FILE and not FILE.exists())
    raw = canonical(measure(True))
    with FILE.open("xb") as out:
        out.write(raw)
    print(len(raw), digest(raw))
    raise SystemExit

# OFFLINE AUDIT

INPUTS = "6af95bf660cb3b39b24379e45c5396e6514fdd9714dc4bb7d53d492daf5db05e"
PIN = "f2c389f57ac1465f14db8a6126611a2afbe12bd46586040f9dc32f2e1c1e7055"


def read():
    raw = FILE.read_bytes()
    need(digest(raw) == PIN)
    doc = json.loads(raw, object_pairs_hook=unique)
    need(canonical(doc) == raw)
    return doc


def timing(values, calls):
    """Each tuple is elapsed ns, CPU ns, time spent in real fsync calls, call count."""
    need(type(values) is list and len(values) == 4)
    need(all(type(v) is int and v >= 0 for v in values))
    elapsed, cpu, blocked, n = values
    need(cpu > 0 and elapsed > blocked and n == calls)
    need(bool(blocked) == bool(calls))
    return values


def total(rows):
    return [sum(column) for column in zip(*rows, strict=True)]


def verify_group(record, size, kind, counts=COUNTS):
    exact(sorted(record), ["inputs", "kind", "size", "trials"])
    exact([record["size"], record["kind"]], [size, kind])
    _, index = fixture(size, kind, counts[-1])
    exact(record["inputs"], index)
    # The four hex digests and UTC seconds have fixed widths for every fixture.
    stub = "0" * 64
    private = len(
        wake.encode(
            [seller.VERSION, seller.PROFILE, SERIES, stub, stub, stub, START, stub]
        )
    )
    pairs = {n: [] for n in counts}
    for run, order in zip(record["trials"], ("live_first", "batch_first"), strict=True):
        exact(sorted(run), ["batch", "live", "order"])
        exact(run["order"], order)
        live = []
        for row, (_, _, length, stamp) in zip(run["live"], index, strict=True):
            exact(row[:3], [length, stamp, private])
            need(len(row) == 4)
            live.append(timing(row[3], 4))
        sequence = counts if order == "live_first" else reversed(counts)
        for row, n in zip(run["batch"], sequence, strict=True):
            need(len(row) == 5)
            exact(row[:3], [n, *index[n - 1][2:]])
            build = timing(row[3], 0)
            save = timing(row[4], 2)
            pairs[n].append(
                {
                    "live": total(live[:n]),
                    "tail": live[n - 1],
                    "build": build,
                    "save": save,
                    "batch": total([build, save]),
                }
            )
    summary = []
    for n, rows in pairs.items():
        summary.append(
            {
                "size": size,
                "kind": kind,
                "count": n,
                "csv_bytes": sum(r[0] for r in index[:n]),
                "post_bytes": sum(r[2] for r in index[:n]),
                "private_bytes": n * private,
                "batch_bytes": index[n - 1][2],
                "pairs_ns": [[r["live"][0], r["batch"][0]] for r in rows],
                **{k: total([r[k] for r in rows]) for k in rows[0]},
            }
        )
    return summary


def grade(doc):
    exact(sorted(doc), ["matrix", "runtime", "sources"])
    exact(doc["sources"], sources())
    need(digest(canonical(doc["sources"])) == INPUTS)
    runtime = doc["runtime"]
    exact(sorted(runtime), ["excluded_wait_ns", "filesystem", "nice", "python"])
    need(type(runtime["filesystem"]) is str and type(runtime["nice"]) is int)
    need(type(runtime["excluded_wait_ns"]) is int and runtime["excluded_wait_ns"] >= 0)
    need(len(runtime["python"]) == 3 and all(type(i) is int for i in runtime["python"]))
    grid = ((size, kind) for size in SIZES for kind in KINDS)
    rows = []
    for group, (size, kind) in zip(doc["matrix"], grid, strict=True):
        rows.extend(verify_group(group, size, kind))
    return rows


if __name__ == "__main__":
    if sys.argv[1:] not in ([], ["--replay"]):
        raise SystemExit(2)
    report = measure() if sys.argv[1:] else read()
    checks = grade(report)
    print("SKU changes snapshots live_ms batch_ms CPU_ratio elapsed_ratio")
    for entry in checks:
        live_wall, live_cpu, _, _ = entry["live"]
        batch_wall, batch_cpu, _, _ = entry["batch"]
        print(
            entry["size"],
            entry["kind"],
            entry["count"],
            f"{live_wall / 2e6:.2f}",
            f"{batch_wall / 2e6:.2f}",
            f"{live_cpu / batch_cpu:.2f}",
            f"{live_wall / batch_wall:.2f}",
        )
