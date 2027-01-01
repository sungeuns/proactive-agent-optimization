"""Explicit, synthetic display grading in the existing isolated OpenClaw host."""

import argparse
import hashlib
import json
import subprocess
from pathlib import Path

from tools.sale_times import require, unique

from . import lantern_flash_host as host
from .lantern_latch_pulse_relay_host import canonical

WORKER = Path(__file__).resolve().with_suffix(".cjs")
CLI = host.ROOT / "tools/lantern_latch_pulse_gap_display.cjs"
PLAN = host.ROOT / "research/lantern-latch-pulse-gap-display-host-plan.ko.md"
FILE = host.ROOT / "results/measured/lantern-latch-pulse-gap-display-host.json"
PLAN_SHA = "365c14aeed4e775df629745d385746fcc4ceb1944e58a777d9a3df53ce6e9b03"
FIXTURE = "b7bacfe9f3489948829c8659b4bd6ee20f513e244e91838571e77c6780eadb0c"
PIN = "59f8a2aa4de13603050d6c1fe3a651ef28113f154aa00b6385922015e64d3d34"


def sources():
    return {
        k: hashlib.sha256(p.read_bytes()).hexdigest()
        for k, p in (
            ("worker", WORKER),
            ("grader", CLI),
            ("plan", PLAN),
            ("sandbox", host.WORKER.with_suffix(".py")),
        )
    }


def sandbox():
    command = host._sandbox()
    for old, new, target in (
        (host.WORKER, WORKER, "/lab/worker.cjs"),
        (host.CLI, CLI, "/tmp/workspace/OfferWatch-Display.cjs"),
    ):
        i = command.index(old)
        require(
            command[i - 1] == "--ro-bind"
            and new.resolve(strict=True) == new
            and new.is_file()
        )
        command[i : i + 2] = [new, target]
    return command


def check(doc):
    sig = sources()
    require(sig["plan"] == PLAN_SHA)
    versions = host.versions()
    del versions["python"]
    rows = []
    for stage in (
        "sample",
        "retry",
        "missing_coverage",
        "missing_visible",
        "bad_count",
        "bad_order",
        "restore",
    ):
        if stage.startswith("bad_"):
            rows.append({"stage": stage, "code": 2, "status": "hold"})
            continue
        b, bounds = {
            "missing_coverage": ([0, 2, 4], [-3, 3]),
            "missing_visible": ([0, 5, 1], [-3, 0]),
        }.get(stage, ([3, 2, 1], [0, 3]))
        rows.append(
            {
                "stage": stage,
                "code": 0,
                "status": "graded",
                "episodes": 6,
                "A": [1, 3, 2],
                "B": b,
                "bounds": bounds,
            }
        )
    expected = {
        "host": versions,
        "sources": sig,
        "fixture": FIXTURE,
        "command_count": 7,
        "rows": rows,
        "source_unchanged": True,
        "scheduled": False,
        "sent": False,
        "may_display": False,
    }
    require(canonical(doc) == canonical(expected))
    return doc


def measure():
    sig = sources()
    require(sig["plan"] == PLAN_SHA)
    run = subprocess.run(
        sandbox(),
        env={},
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        check=True,
        timeout=90,
    )
    data = json.loads(run.stdout, object_pairs_hook=unique)
    require("sources" not in data)
    return check(data | {"sources": sig})


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    require(hashlib.sha256(raw).hexdigest() == PIN and raw == canonical(doc))
    return check(doc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--measure", action="store_true")
    group.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.measure:
        data = measure()
        with FILE.open("xb") as f:
            f.write(canonical(data))
        print(hashlib.sha256(FILE.read_bytes()).hexdigest())
    else:
        data = read()
        if args.replay:
            require(measure() == data)
    print(data["command_count"], "isolated display checks")
