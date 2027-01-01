"""Native frame observations on isolated local sessions, with no external sends."""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path

from optional.native_display import ROOT, desktop, ms, must
from optional.native_worker import change, now, second
from pao.core import Merchant
from pilot.display import grade
from pilot.display_cli import compare, single_timely

ART = ROOT / "artifacts/native"
WORKER = (sys.executable, "-B", "-m", "optional.native_worker")
GAP = 100
BLOCKS = ((5, 0, 0), (7, 0, 0), (9, 0, 0), (7, 350, 0), (7, 350, 1))
READERS = ("limited", "strong")


def publish(path, raw):
    """Replace each pending marker or report only after writing a whole file."""
    with tempfile.TemporaryDirectory(dir=path.parent) as staging:
        target = Path(staging) / path.name
        target.write_bytes(raw)
        target.replace(path)


def write(path, data):
    publish(path, (json.dumps(data, sort_keys=True, indent=2) + "\n").encode())


def observe(screens, samples, origin):
    for screen, series in zip(screens, samples, strict=True):
        early = now()
        pixels = screen.pixels()
        late = now()
        state = screen.templates.get(hashlib.sha256(pixels).hexdigest(), "unknown")
        # Bracket an appearance conservatively. Hashing immutable bytes is
        # post-processing and does not increase the capture interval.
        if not 0 <= late - early <= 2:
            state = "unknown"
        stamp = early if state == "blank" else late
        must(not series or stamp - origin > series[-1][0], "unstable frame clock")
        series.append([stamp - origin, state])


def check_drift(epoch, monotonic):
    must(abs((now() - epoch) - (ms() - monotonic)) <= 20, "unstable clock")


def launch(folder, screens, number, start, lag, offset):
    epoch, mono = now(), ms()
    origin = epoch // 1000 + 1
    opening = origin + start
    closing = opening + 2
    zero = origin * 1000
    store = Merchant(folder / "seller.sqlite", second)
    change(store, 1, 900000, origin + 20)
    # The first interpreter exits, including the actual browser, before the second starts.
    setup = subprocess.run(
        [
            *WORKER,
            "setup",
            str(folder),
            str(origin),
            str(opening),
            str(offset),
            str(number % 2),
        ],
        cwd=ROOT,
        capture_output=True,
        check=True,
        timeout=35,
    )
    inputs = json.loads(setup.stdout)
    setup_end = now() - zero
    watch_from = min(origin + 8, opening) * 1000 - 250
    watch_to = max((origin + 8) * 1000 + 800, closing * 1000 + 500)
    must(now() < watch_from, "late page setup")
    traces = [[] for _ in screens]
    jobs = {}
    released = closed = armed = None
    with subprocess.Popen(
        [*WORKER, "resume", str(folder)],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stdin=subprocess.DEVNULL,
        bufsize=0,
    ) as proc:
        try:
            os.set_blocking(proc.stdout.fileno(), False)
            data = b""
            while now() < watch_to:
                chunks = proc.stdout.read()
                if chunks:
                    data += chunks
                if now() >= watch_from:
                    observe(screens, traces, zero)
                if released is None and now() >= opening * 1000 + lag:
                    change(store, 2, 700000, closing)
                    released = now() - zero
                if closed is None and now() >= closing * 1000:
                    change(store, 3, 900000, origin + 20)
                    closed = now() - zero
                while b"\n" in data:
                    line, data = data.split(b"\n", 1)
                    row = json.loads(line)
                    if "ready" in row:
                        armed = row["ready"] - zero
                        must(row["ready"] < watch_from, "late resume")
                        continue
                    i = row.pop("index")
                    must(
                        i not in jobs and armed is not None, "unexpected worker result"
                    )
                    until = row.pop("payload_until")
                    for field in ("due", "read", "committed"):
                        if row[field] is not None:
                            row[field] -= zero
                    if until and now() < until:
                        row["request"] = now() - zero
                        screens[i].send(timeout=460)
                        row["accepted"] = now() - zero
                    jobs[i] = row
                if proc.poll() not in (None, 0):
                    raise RuntimeError("worker failed")
                time.sleep(0.005 if now() >= watch_from - 20 else 0.015)
            must(
                proc.wait(timeout=2) == 0 and len(jobs) == len(inputs) == 4,
                "missing worker read",
            )
        finally:
            if proc.poll() is None:
                proc.terminate()
    check_drift(epoch, mono)
    block = {
        "block": number,
        "reverse_ties": bool(number % 2),
        "announced": start * 1000,
        "lag": lag,
        "offset": offset * 1000,
        "activated": released,
        "deadline": closing * 1000 - zero,
        "restored": closed,
        "setup_exited": setup_end,
        "worker_ready": armed,
        "cases": [],
    }
    for i, item in enumerate(inputs):
        must(
            item["closed"] and jobs[i]["scheduled"] == (item["start"] is not None),
            "wrong calendar",
        )
        record = {"arm": item["arm"], "reader": item["reader"], **jobs[i]}
        record["evidence"] = grade(
            samples=traces[i], start=released, end=block["deadline"], max_gap=GAP
        )
        block["cases"].append(record)
    return block, traces


def rotate(screens, i):
    k = i % len(screens)
    return screens[k:] + screens[:k]


def clear(screens):
    for s in screens:
        must(s.state() == "blank", "prior notification remains")


@contextmanager
def calendar_attempt(rounds):
    """Invalidate prior results before calibration, even if the first lane fails."""
    plan = [
        {
            "id": f"P{i:03d}",
            "start_s": start,
            "lag_ms": lag,
            "offset_s": offset,
            "reverse_ties": bool(i % 2),
        }
        for i, (start, lag, offset) in enumerate(BLOCKS * rounds, 1)
    ]
    attempt = {
        "virtual": True,
        "rounds": rounds,
        "plan": plan,
        "completed_blocks": 0,
        "max_gap": GAP,
    }

    def mark(status):
        for name in ("calendar", *(f"clock-{reader}" for reader in READERS)):
            write(ART / f"{name}.json", {**attempt, "status": status})

    try:
        mark("pending")
        yield attempt
    except BaseException:
        mark("aborted")
        raise


def calendar(screens, attempt):
    results = []
    exports = {key: {"max_gap": GAP, "plan": [], "observations": []} for key in READERS}
    for n, spec in enumerate(attempt["plan"]):
        clear(screens)
        with tempfile.TemporaryDirectory() as path:
            block, traces = launch(
                Path(path),
                rotate(screens, n),
                n + 1,
                spec["start_s"],
                spec["lag_ms"],
                spec["offset_s"],
            )
        results.append(block)
        for reader, file in exports.items():
            mission = {
                "id": spec["id"],
                "start": block["activated"],
                "end": block["deadline"],
                "revoked": None,
                "eligible": True,
            }
            file["plan"].append(mission)
            for row, trace in zip(block["cases"], traces, strict=True):
                if row["reader"] == reader:
                    file["observations"].append(
                        {**mission, "arm": row["arm"], "samples": trace}
                    )
        attempt["completed_blocks"] = n + 1
        deadline = min(block["deadline"], block["activated"] + 900_000)
        print(
            n + 1,
            " ".join(
                f"{r['arm']}-{r['reader']}={single_timely(r['evidence'], deadline)}"
                for r in block["cases"]
            ),
            flush=True,
        )
    paired = {}
    for reader, file in exports.items():
        raw = (json.dumps(file, separators=(",", ":")) + "\n").encode()
        paired[reader] = {
            "sha256": hashlib.sha256(raw).hexdigest(),
            "summary": compare(raw),
        }
        publish(ART / f"clock-{reader}.json", raw)
    return {"blocks": results, "paired": paired}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("test", choices=["calendar", "queue", "recall"])
    parser.add_argument("--rounds", type=int, choices=range(1, 11), default=2)
    parser.add_argument("--capture", action="store_true")
    args = parser.parse_args()
    ART.mkdir(parents=True, exist_ok=True)
    with ExitStack() as exits:
        if args.test == "calendar":
            attempt = exits.enter_context(calendar_attempt(args.rounds))
        else:
            write(
                ART / (args.test + ".json"),
                {"virtual": True, "rounds": args.rounds, "status": "pending"},
            )
        screens = [exits.enter_context(desktop()) for _ in range(4)]
        for i, display in enumerate(screens):
            display.calibrate(
                ART / "calibration.png" if args.capture and i == 0 else None
            )
            must(
                display.templates == screens[0].templates, "unequal screen calibration"
            )
        report = {
            "virtual": True,
            "rounds": args.rounds,
            "templates": screens[0].templates,
        }
        if args.test == "calendar":
            report.update(calendar(screens, attempt))
        else:
            if args.test == "recall":
                from optional.native_recall import run
            else:
                from optional.native_queue import run

            report.update(run(screens, args.rounds))
        write(ART / (args.test + ".json"), report)


if __name__ == "__main__":
    main()
