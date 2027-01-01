"""Replay recorded one-shot decisions on isolated, calibrated Xvfb screens.

Run /usr/bin/python3 -B -m optional.slot_screens OUTPUT.json < panel.json.
Only the due times go into subscription setup. A new worker gets the saved
subscriptions and merchant stores. The observer controls the actual campaigns.
"""

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from contextlib import ExitStack
from itertools import groupby
from pathlib import Path

from optional.native_display import ROOT, desktop, ms, must
from optional.native_trials import (
    GAP,
    WORKER,
    check_drift,
    clear,
    observe,
    publish,
    rotate,
)
from optional.native_worker import MARKET, change, now, second
from pao.core import Agent, Merchant
from pao.schedule import Schedule
from pilot.display import STATES, grade

SLOT = 9


def validate(panel):
    must(
        isinstance(panel, dict) and panel.keys() == {"lanes", "cases"}, "invalid panel"
    )
    lanes, cases = panel["lanes"], panel["cases"]
    must(
        isinstance(lanes, list)
        and 1 <= len(lanes) <= 16
        and all(isinstance(name, str) and name.strip() for name in lanes)
        and len(set(lanes)) == len(lanes),
        "expected distinct lanes",
    )
    must(isinstance(cases, list) and 1 <= len(cases) <= 100, "expected 1–100 cases")
    seen = set()
    for row in cases:
        must(
            isinstance(row, dict)
            and row.keys() == {"id", "start", "lag", "price", "due"}
            and isinstance(row["id"], str)
            and row["id"].strip()
            and row["id"] not in seen
            and all(type(row[key]) is int for key in ("start", "lag", "price"))
            and 1 <= row["start"] <= 6
            and row["lag"] in (0, 350)
            and row["price"] in (700000, 700001)
            and isinstance(row["due"], list)
            and len(row["due"]) == len(lanes)
            and all(type(due) is int and 1 <= due <= 7 for due in row["due"]),
            "invalid case",
        )
        seen.add(row["id"])


def encode(samples):
    """Group consecutive identical states without rounding or dropping samples."""
    previous = 0
    frames = []
    for state, run in groupby(samples, key=lambda sample: sample[1]):
        deltas = []
        for stamp, _ in run:
            deltas.append(stamp - previous)
            previous = stamp
        frames.append([state, deltas])
    return frames


def decode(frames):
    """Decode frame runs. Each timestamp is relative to this case's zero, in ms."""
    samples = []
    stamp = 0
    for state, deltas in frames:
        must(state in STATES and isinstance(deltas, list) and deltas, "invalid run")
        for delta in deltas:
            must(type(delta) is int and delta >= (1 if samples else 0), "invalid delta")
            stamp += delta
            samples.append([stamp, state])
    return samples


def setup(folder, origin, choices):
    """A separate interpreter creates and authorizes the watches, then exits."""
    for group, times in enumerate(choices):
        path = folder / f"case-{group:03d}"
        path.mkdir(mode=0o700)
        base = origin + SLOT * group
        baseline = Merchant(path / "seller.sqlite", second)
        change(baseline, 1, 900000, base + SLOT + 1)
        rows = []
        for i, due in enumerate(times):
            agent = Agent(path / f"agent-{i}.sqlite", second)
            offer = baseline.read("Q")
            sid = agent.propose(
                offer,
                "local-only",
                approved=True,
                ceiling=700000,
                kind="price",
                expires=base + SLOT + 1,
            )
            must(
                agent.decide(sid, offer, 1, "setup", activate=True) == "duplicate",
                "grant",
            )
            cal = Schedule(agent)
            cal.approve(sid, approved=True, market=MARKET, offset=0)
            start = base + due
            status = cal.suggest(
                sid, sku="Q", market=MARKET, revision=1, start=start, end=start + 2
            )
            must(status == "scheduled" and cal.next_due() == start, "failed to arm")
            rows.append({"sub": sid, "fallback": start, "rank": -i if group % 2 else i})
        (path / "pending.json").write_text(json.dumps(rows), encoding="utf-8")


def collect(proc, folder, screens, origin, panel, report):
    zero = origin * 1000
    data = b""
    os.set_blocking(proc.stdout.fileno(), False)
    for group, spec in enumerate(panel["cases"]):
        base = origin + SLOT * group
        store = Merchant(folder / f"case-{group:03d}/seller.sqlite", second)
        lanes = rotate(screens, group)
        clear(lanes)
        samples = [[] for _ in lanes]
        jobs = {}
        activated = restored = None
        deadline = (spec["start"] + 2) * 1000
        offset = base * 1000
        while now() - offset < 8600:
            incoming = proc.stdout.read()
            if incoming:
                data += incoming
            t = now() - offset
            if t >= 0:
                observe(lanes, samples, offset)
            if activated is None and t >= spec["start"] * 1000 + spec["lag"]:
                change(store, 2, spec["price"], base + spec["start"] + 2)
                activated = now() - offset
                must(activated < deadline, "activation after deadline")
            if restored is None and t >= deadline:
                change(store, 3, 900000, base + SLOT + 1)
                restored = now() - offset
            while b"\n" in data:
                line, data = data.split(b"\n", 1)
                row = json.loads(line)
                if "ready" in row:
                    must(
                        "worker_ready" not in report and row["ready"] < zero,
                        "late restart",
                    )
                    report["worker_ready"] = row["ready"] - zero
                    continue
                i = row.pop("index")
                must(
                    "worker_ready" in report
                    and row.pop("group", 0) == group
                    and 0 <= i < len(lanes)
                    and i not in jobs
                    and row["scheduled"]
                    and row["due"] == offset + spec["due"][i] * 1000,
                    "unexpected worker event",
                )
                until = row.pop("payload_until")
                for key in ("due", "read", "committed"):
                    if row[key] is not None:
                        row[key] -= offset
                row["request"] = row["accepted"] = None
                if until and now() < until:
                    row["request"] = now() - offset
                    lanes[i].send(timeout=460)
                    row["accepted"] = now() - offset
                jobs[i] = row
            must(proc.poll() in (None, 0), "reader failed")
            time.sleep(0.015 if t >= -100 else 0.05)
        must(
            len(jobs) == len(lanes) and restored is not None,
            "missing jobs or restoration",
        )
        clear(lanes)
        for i, series in enumerate(samples):
            frames = encode(series)
            must(decode(frames) == series, "failed to preserve observations")
            jobs[i]["frames"] = frames
            jobs[i]["evidence"] = grade(
                samples=series,
                start=activated,
                end=deadline,
                eligible=spec["price"] == 700000,
                max_gap=GAP,
            )
        report["cases"].append(
            {
                **spec,
                "activated": activated,
                "deadline": deadline,
                "restored": restored,
                "reverse_ties": bool(group % 2),
                "jobs": [jobs[i] for i in range(len(lanes))],
            }
        )
        print(f"{group + 1}/{len(panel['cases'])} slots observed", flush=True)
    must(
        proc.wait(timeout=3) == 0 and not data and not proc.stdout.read(),
        "unconsumed events",
    )


def run(panel):
    report = {
        "virtual": True,
        "slot_ms": SLOT * 1000,
        "max_gap": GAP,
        "lanes": panel["lanes"],
        "cases": [],
    }
    with ExitStack() as exits:
        screens = [exits.enter_context(desktop()) for _ in panel["lanes"]]
        for screen in screens:
            screen.calibrate()
            must(screen.templates == screens[0].templates, "calibration mismatch")
        report["templates"] = screens[0].templates
        folder = Path(
            exits.enter_context(
                tempfile.TemporaryDirectory(dir="/tmp", prefix="ow-slot-")
            )
        )
        choices = [case["due"] for case in panel["cases"]]
        origin = second() + 6 + len(screens) * len(choices) // 75
        # Deliberately omit the campaign start times, prices and delays.
        subprocess.run(
            [
                sys.executable,
                "-B",
                "-c",
                (
                    "import sys,json; from pathlib import Path; from optional.slot_screens import setup; "
                    "setup(Path(sys.argv[1]), int(sys.argv[2]), json.load(sys.stdin))"
                ),
                str(folder),
                str(origin),
            ],
            cwd=ROOT,
            input=json.dumps(choices).encode(),
            check=True,
            timeout=45,
        )
        report["setup_exited"] = now() - origin * 1000
        must(report["setup_exited"] < 0, "late setup")
        epoch, mono = now(), ms()
        with subprocess.Popen(
            [*WORKER, "cohort", str(folder)],
            cwd=ROOT,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            bufsize=0,
        ) as proc:
            try:
                collect(proc, folder, screens, origin, panel, report)
            finally:
                if proc.poll() is None:
                    proc.terminate()
        check_drift(epoch, mono)
    return {**report, "status": "complete"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new JSON report path")
    path = parser.parse_args().output
    panel = json.load(sys.stdin)
    validate(panel)
    attempt = {"virtual": True, "plan": panel}
    with path.open("x", encoding="utf-8") as out:
        json.dump({**attempt, "status": "pending"}, out)
    try:
        data = run(panel)
        publish(path, (json.dumps(data, separators=(",", ":")) + "\n").encode())
    except BaseException:
        publish(path, json.dumps({**attempt, "status": "aborted"}).encode())
        raise


if __name__ == "__main__":
    main()
