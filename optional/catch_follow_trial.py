"""Offline replay cost of an already published hourly journal on one machine."""

import argparse
import json
import platform
import random
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path
from statistics import median

from tools import offerwatch_catch_follow as follow
from tools import offerwatch_catch_pages as pages
from tools.lantern_latch_pulse_gap_window_overlap_run import view

from .catch_kit import PARTS
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

PIN = "4eefdf1b55b51a9f821d895fbb1437a766aced26202e04e6fb6137ad39067533"
FILE = ROOT / "results/measured/catch-follow-trial.json"
PLAN = ROOT / "research/catch-follow-plan.ko.md"
USER = {"series": "Store", "sku": "BOOK", "cap": 100000, "stop": 700000}
CASES = ["book", "steady", "churn"]
JOBS = [(style, route) for style in ("cli", "warm") for route in ("pages", "follow")]
SEED = 4173


def sources():
    raw = Path(__file__).read_bytes()
    marker = f'PIN = "{PIN}"'.encode()
    need(raw.count(marker) == 1)
    return {
        "plan": digest(PLAN.read_bytes()),
        "trial": digest(raw.replace(marker, b'PIN = ""')),
        "runtime": {name: digest((ROOT / name).read_bytes()) for name in PARTS},
    }


def stamp(i):
    return 100 + 3600 * i


def samples(case):
    records = []
    last = None
    for i in range(168):
        extra = (
            {}
            if case == "book"
            else {
                f"P{k:04d}": 10300 + k + (i % 2 if case == "churn" else 0)
                for k in range(999)
            }
        )
        current = [stamp(i), {"BOOK": 120000 if i == 166 else 99000, **extra}]
        records.append(pages.publish("Store", [last, current] if i else [current]))
        last = current
    return records


def costs(lines):
    sizes = [len(row) + 1 for row in lines]
    return {
        "sha": digest(b"\n".join(lines) + b"\n"),
        "opening": sum(sizes[:4]),
        "suffix": sum(sizes[4:]),
        "file": sum(sizes),
        "hourly_full_after_signup": sum(sum(sizes[:n]) for n in range(4, 169)),
    }


def run(root, lines, style, route):
    with tempfile.TemporaryDirectory(dir=root) as d:
        db = Path(d) / "watch.db"
        runtime = {"pages": pages, "follow": follow}[route]

        def call(op, i, now, body=b""):
            end = stamp(i)
            if style == "cli":
                args = [
                    sys.executable,
                    "-I",
                    "-B",
                    "-S",
                    str(root / "run.zip"),
                    route,
                    op,
                    str(db),
                ]
                if op == "init":
                    args.append(str(root / "private.json"))
                got = subprocess.run(
                    [*args, str(end), str(now)],
                    input=body,
                    capture_output=True,
                    timeout=20,
                    check=True,
                )
                need(not got.stderr)
                return json.loads(got.stdout)
            event = [("sync" if op == "init" else op), now, end]
            if op in ("init", "sync"):
                event.append(body.decode("ascii"))
            return runtime.handle(db, event, USER if op == "init" else None)

        open_file = b"\n".join(lines[:4]) + b"\n"
        full = b"\n".join(lines) + b"\n"
        first = [(3, open_file)] if route == "follow" else list(enumerate(lines[:4]))
        rest = [(167, full)] if route == "follow" else list(enumerate(lines[4:], 4))
        for j, (i, raw) in enumerate(first):
            exact(call("sync" if j else "init", i, stamp(3), raw), view("stored"))
        start = time.perf_counter_ns()
        for i, raw in rest:
            exact(call("sync", i, stamp(167), raw), view("stored"))
        elapsed = time.perf_counter_ns() - start
        exact(
            call("take", 167, stamp(167)),
            view("review", observed=stamp(167), total=99000, over_at=stamp(166)),
        )
        exact(call("take", 167, stamp(167)), view("empty"))
        return elapsed


def timing(series):
    return {
        style: {
            route: {
                "ns": series[style, route],
                "median_ns": median(series[style, route]),
                "sync_calls": 164 if route == "pages" else 1,
                "all_calls": 170 if route == "pages" else 4,
            }
            for route in ["pages", "follow"]
        }
        for style in ["cli", "warm"]
    }


def measure():
    meta = {"source": sources(), "python": platform.python_version(), "samples": {}}
    order = random.Random(SEED)
    with tempfile.TemporaryDirectory() as d:
        root = Path(d).resolve()
        cfg = root / "private.json"
        cfg.touch(mode=0o600)
        cfg.write_bytes(canonical(USER))
        with zipfile.ZipFile(root / "run.zip", "x") as z:
            z.writestr(
                "__main__.py", b"from tools.offerwatch_catch_local import run\nrun()\n"
            )
            for name in ("tools", "optional"):
                z.writestr(name + "/__init__.py", b"")
            for name in PARTS:
                z.write(ROOT / name, name)
        for case in CASES:
            lines = samples(case)
            series = {job: [] for job in JOBS}
            for _ in range(3):
                jobs = JOBS.copy()
                order.shuffle(jobs)
                for job in jobs:
                    series[job].append(run(root, lines, *job))
            meta["samples"][case] = {"bytes": costs(lines), **timing(series)}
            print(
                case,
                {"/".join(job): median(s) // 1000 for job, s in series.items()},
                flush=True,
            )
    return meta


def verify(raw):
    obj = json.loads(raw)
    need(raw == canonical(obj))
    exact(obj["source"], sources())
    exact(sorted(obj["samples"]), sorted(CASES))
    for case, info in obj["samples"].items():
        series = {job: info[job[0]][job[1]]["ns"] for job in JOBS}
        need(
            all(
                len(row) == 3 and all(type(t) is int and t > 0 for t in row)
                for row in series.values()
            )
        )
        exact(info, {"bytes": costs(samples(case)), **timing(series)})


def main():
    opts = argparse.ArgumentParser()
    opts.add_argument("--measure", action="store_true")
    args = opts.parse_args()
    if args.measure:
        raw = canonical(measure())
        verify(raw)
        with FILE.open("xb") as fh:
            fh.write(raw)
        print(digest(raw))
    else:
        raw = FILE.read_bytes()
        need(digest(raw) == PIN)
        verify(raw)
        print("Follow offline replay costs verified")


if __name__ == "__main__":
    main()
