"""Exercise the watch and report CLIs in one disposable, cart-free local lab."""

import argparse
import json
import shutil
import subprocess
import time
from pathlib import Path

from tools.sale_times import require, unique

from . import patrol_store as fixture

REPORT = fixture.ROOT / "tools/patrol_report.cjs"

# Forward the original isolated wp command and its stdout unchanged. A single
# byte per successful read synchronizes our edits with the CLI's one-second gap.
WRAPPER = """#!/bin/sh
set -eu
"$OW_LAB/wp" "$@"
printf . >> "$OW_LAB/probe/ticks"
"""


def one_line(stdout, stderr):
    require(not stderr and stdout.endswith(b"\n") and stdout.count(b"\n") == 1)
    data = json.loads(stdout, object_pairs_hook=unique)
    require((json.dumps(data, separators=(",", ":")) + "\n").encode() == stdout)
    return data


def check_trace(trace):
    # Check the complete output schema rather than searching for a few example
    # identifiers. Only relative times and the three expected amounts can occur.
    version, samples = trace
    require(version == "patrol-1" and len(samples) == 3)
    times = []
    for index, (start, finish, items) in enumerate(samples):
        require(
            type(start) is int and type(finish) is int and 0 <= start < finish < 100000
        )
        require(start == 0 if index == 0 else start - times[-1][1] >= 999)
        member = (37, 38, 37)[index]
        expected = [[9700 + i, 0 if i == member else 301, 301] for i in range(34, 42)]
        require(items == expected and all(type(v) is int for row in items for v in row))
        times.append([start, finish])
    return times


def expected_report(zone):
    # No price or stock changes. Only the exception toggles which item fits.
    one = int(zone == "special")
    initial = {"checks": 8, "found": one, "timely": one}
    return {
        "version": "patrol-report-1",
        "format": zone,
        "budgetMinor": 10000,
        "size": 8,
        "known": 8,
        "steps": 3,
        "firsts": 2 * one,
        "tally": {
            "start": one,
            "listed": 0,
            "shipping": one,
            "unit": 0,
            "both": 0,
            "never": 8 - 2 * one,
            "unknown": 0,
        },
        "exits": 2 * one,
        "repeat": one,
        "anyBudget": one,
        "once": initial,
        "changes": initial,
        "complete": {"checks": 2 * one, "found": 2 * one, "timely": 2 * one},
        "best": {"step": 0, **initial},
        "edits": 4 * one,
        "flag": {"checks": 8 + one, "found": 2 * one, "timely": 2 * one},
        "cadence": {"2": [{"found": one, "timely": one}] * 2},
    }


def watch(ask, ids, runtime, node):
    root = runtime["root"]
    probe = root / "probe"
    probe.mkdir(mode=0o700)
    wrapper = probe / "wp"
    with wrapper.open("x") as file:
        file.write(WRAPPER)
    wrapper.chmod(0o700)
    ticks = probe / "ticks"
    ticks.touch(mode=0o600, exist_ok=False)
    env = runtime["env"] | {"PATH": str(probe) + ":" + runtime["env"]["PATH"]}
    cmd = [
        node,
        fixture.SCRIPT,
        "watch",
        "--allow-local",
        runtime["site"],
        ",".join(map(str, ids)),
        "3",
        "1",
    ]
    with subprocess.Popen(
        cmd,
        cwd=root,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    ) as child:
        try:
            for n, key in enumerate(("move", "restore"), 1):
                deadline = time.monotonic() + 35
                while ticks.stat().st_size < n:
                    require(
                        child.poll() is None and time.monotonic() < deadline,
                        "Missing WP-CLI observation.",
                    )
                    time.sleep(0.01)
                require(
                    ask("patrol_edit", **(fixture.DEFAULT | fixture.STEPS[key]))
                    == {"applied": True}
                )
            stdout, stderr = child.communicate(timeout=40)
            require(child.returncode == 0 and ticks.read_bytes() == b"...")
        finally:
            if child.poll() is None:
                child.terminate()
                child.wait(timeout=35)
    times = check_trace(one_line(stdout, stderr))
    path = probe / "observations.json"
    with path.open("xb") as file:
        file.write(stdout)
    return path, times


def exercise():
    node = shutil.which("node")
    require(node and Path(node).is_absolute())
    with fixture.store() as (ask, ids, runtime):
        path, times = watch(ask, ids, runtime, node)
        reports = {}
        for zone in ("special", "default"):
            proc = subprocess.run(
                [node, REPORT, zone, "10000", path],
                cwd=runtime["root"],
                env=runtime["env"],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=15,
                check=True,
            )
            actual = one_line(proc.stdout, proc.stderr)
            expected = expected_report(zone)
            require(actual == expected)
            reports[zone] = actual
        require(ask("orders") == {"count": 0})
        return {
            "timesMs": times,
            "traceBytes": path.stat().st_size,
            "orders": 0,
            "reports": reports,
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", required=True)
    parser.parse_args()
    print(json.dumps(exercise(), separators=(",", ":")))


if __name__ == "__main__":
    main()
