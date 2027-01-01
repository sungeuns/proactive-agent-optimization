"""Bounded loopback measurements of conditional sale checks from synthetic watchers."""

import argparse
import json
import math
import os
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path

from tools.notice_changes import page, tag

from .woo.blind import ms
from .woo.probe import ROOT, tick
from .woo.reader import SKU
from .woo.recheck_reader import due, fetch
from .woo.recheck_trial import Handler, Origin, host

REPORT = ROOT / "results/recheck-load.json"
TIMES = ("2032-01-03T01:00:00Z", "2032-01-03T03:00:00Z", None)
TAGS = tuple(tag(page(SKU, t)) for t in TIMES)
METHODS = ("wait", "poll", "spread", "one_wait", "one_poll")
PLAN = tuple(
    (n, "change", r, mode)
    for n in (10, 64)
    for r in (1, 2)
    for mode in (METHODS if r == 1 else METHODS[::-1])
) + tuple((64, "quiet", 1, m) for m in METHODS)


def micros():
    return time.monotonic_ns() // 1000


@contextmanager
def meter(server):
    """Observe accepted work, omitting the socket backlog and initial warm reads."""
    finish = server.process_request_thread
    lock = threading.Condition()
    spans = []
    pending = 0

    def traced(request, client):
        nonlocal pending
        with lock:
            pending += 1
            first = micros()
        try:
            finish(request, client)
        finally:
            with lock:
                spans.append((first, micros()))
                pending -= 1
                lock.notify_all()

    server.process_request_thread = traced
    try:
        yield spans
    finally:
        with lock:
            if not lock.wait_for(lambda: pending == 0, timeout=3):
                raise RuntimeError("Active requests after client completion")
        server.process_request_thread = finish


def peak(intervals):
    events = []
    for a, b in intervals:
        if b < a:
            raise ValueError("Time moved backwards")
        if b > a:
            events.extend(((a, 1), (b, -1)))
    busy = high = 0
    for _, delta in sorted(events):
        busy += delta
        high = max(high, busy)
    return high


def delays(series):
    values = sorted(series)
    if not values:
        return {"n": 0}
    return {
        "n": len(values),
        "p50": values[math.ceil(0.5 * len(values)) - 1],
        "p95": values[math.ceil(0.95 * len(values)) - 1],
        "max": values[-1],
    }


def summary(row):
    calls = [c for reader in row["readers"] for c in reader]
    clients = [(c[1], c[2]) for c in calls]
    receipts = row["applied"]
    stats = {
        "get": len(calls),
        "warm": len(row["readers"]),
        "response_304": sum(c[3] == 304 for c in calls),
        "bytes": sum(c[4] for c in calls),
        "peak_client": peak(clients),
        "peak_server": peak(row["server"]),
        "client_us": sum(b - a for a, b in clients),
        "server_us": sum(b - a for a, b in row["server"]),
        "roundtrip_us": delays(b - a for a, b in clients),
        "through_us": max(b for _, b in clients),
    }
    for revision, key in enumerate(("changed", "cancelled"), 1):
        if row["updates"]:
            t = row["updates"][revision - 1]
            stats[key] = delays(
                after - t for log in receipts for idx, after in log if idx == revision
            )
    return stats


def run_one(n, scenario, rep, mode):
    if (n, scenario, rep, mode) not in PLAN:
        raise ValueError("Unexpected load plan")
    shared = mode.startswith("one_")
    waiting = mode.endswith("wait")
    quiet = scenario == "quiet"
    total = 1 if shared else n
    rounds = (1 if quiet else 2) if waiting else (6 if quiet else 3)
    window = 6000 if quiet else 3000
    watchers = [[] for _ in range(n)]
    barrier = threading.Barrier(total + 1, timeout=15)
    launch = threading.Event()
    key = "e" if waiting else "g"
    with host() as server:
        if type(server) is not Origin or server.RequestHandlerClass is not Handler:
            raise RuntimeError("Expected the lab origin")
        server.replace(TIMES[0])
        port = server.server_port
        # Initial loads are serial, before the measurement interval.
        prime = [fetch(port, key) for _ in range(total)]
        if any(
            r["status"] != 200 or r["tag"] != TAGS[0] or r["start"] != TIMES[0]
            for r in prime
        ):
            raise RuntimeError("Unexpected initial notice")

        def read(i):
            previous = prime[i]
            checks = []
            barrier.wait()
            if not launch.wait(5):
                raise RuntimeError("No common start")
            for step in range(rounds):
                delta = 0 if waiting else step * 1000
                if mode == "spread":
                    delta += i * 1000 // total
                tick((base + delta) / 1000)
                if ms() >= base + window:
                    break
                before = micros() - zero
                item = fetch(port, key, previous, wait=waiting)
                after = micros() - zero
                idx = TAGS.index(item["tag"])
                if item["start"] != TIMES[idx] or item["if"] != previous["tag"]:
                    raise RuntimeError("Incorrect conditional transfer")
                checks.append(
                    [
                        step,
                        before,
                        after,
                        item["status"],
                        item["bytes"],
                        TAGS.index(item["if"]),
                        idx,
                    ]
                )
                if item["status"] == 200:
                    for actor in range(n) if shared else [i]:
                        # Each synthetic watcher recomputes its local time pair;
                        # only the public checkout-independent notice is shared.
                        alarms = due(item["start"])
                        if len(alarms) != (0 if idx == 2 else 2):
                            raise RuntimeError("Unexpected schedule")
                        watchers[actor].append([idx, micros() - zero])
                    previous = item
                    if item["start"] is None:
                        break
            return checks

        with meter(server) as intervals, ThreadPoolExecutor(total) as pool:
            readers = [pool.submit(read, i) for i in range(total)]
            barrier.wait()
            base = ms() + 100
            zero = micros() + 100000
            launch.set()
            edits = []
            if not quiet:
                for revision, delay in enumerate((600, 1600), 1):
                    tick((base + delay) / 1000)
                    # Keep handlers behind the same condition until the
                    # monotonic publication time has also been recorded.
                    with server.changed:
                        server.replace(TIMES[revision])
                        edits.append(micros() - zero)
            tick((base + window) / 1000)
            results = [f.result() for f in readers]
        row = {
            "spec": [n, scenario, rep, mode],
            "updates": edits,
            "readers": results,
            "applied": watchers,
            "server": sorted([a - zero, b - zero] for a, b in intervals),
        }
        if len(row["server"]) != sum(map(len, results)):
            raise RuntimeError("Request counters differ")
        row["summary"] = summary(row)
        return row


def run():
    if ROOT != Path("/lab") or os.environ.get("HOME") != "/tmp":
        raise RuntimeError("Expected isolated worker")
    rows = []
    for spec in PLAN:
        r = run_one(*spec)
        rows.append(r)
        print(
            spec,
            r["summary"]["peak_server"],
            r["summary"].get("changed"),
            file=sys.stderr,
            flush=True,
        )
    print(
        json.dumps(
            {
                "python": sys.version.split()[0],
                "backlog": Origin.request_queue_size,
                "tags": TAGS,
                "examples": TIMES,
                "rows": rows,
            },
            separators=(",", ":"),
        )
    )


def capture():
    """Only synthetic content and the system Python are mounted in this namespace."""
    args = [
        "bwrap",
        "--die-with-parent",
        "--unshare-net",
        "--unshare-pid",
        "--unshare-ipc",
        "--ro-bind",
        "/usr",
        "/usr",
        "--symlink",
        "usr/lib",
        "/lib",
        "--symlink",
        "usr/lib64",
        "/lib64",
        "--symlink",
        "usr/bin",
        "/bin",
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--tmpfs",
        "/tmp",
    ]
    for name in ("optional", "tools", "pilot", "pao"):
        args.extend(["--ro-bind", str(ROOT / name), "/lab/" + name])
    args.extend(
        [
            "--chdir",
            "/lab",
            "--clearenv",
            "--setenv",
            "HOME",
            "/tmp",
            "--setenv",
            "LANG",
            "C.UTF-8",
            "--",
            "/usr/bin/python3",
            "-B",
            "-m",
            "optional.recheck_load",
            "--worker",
        ]
    )
    return subprocess.check_output(args, timeout=200)


def validate(data):
    if (
        data["tags"] != list(TAGS)
        or data["examples"] != list(TIMES)
        or data["backlog"] != Origin.request_queue_size
    ):
        raise ValueError("Load fixture changed")
    for spec, row in zip(PLAN, data["rows"], strict=True):
        if tuple(row["spec"]) != spec or row["summary"] != summary(row):
            raise ValueError("Recorded load differs")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    action.add_argument("--save", action="store_true")
    action.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if args.worker:
        run()
    elif args.save:
        output = capture()
        validate(json.loads(output))
        REPORT.write_bytes(output)
    else:
        validate(json.loads(REPORT.read_bytes()))
