"""Exploratory 32-phase sweep on four private real-time renderers."""

import hashlib
import json
import os
import subprocess
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path

from optional.native_display import ROOT, desktop, ms, must
from optional.native_trials import (
    ART,
    GAP,
    READERS,
    WORKER,
    check_drift,
    clear,
    observe,
    publish,
    rotate,
    write,
)
from optional.native_worker import change, now, second
from pao.core import Merchant
from pilot.display import grade
from pilot.display_cli import compare

PLAN = tuple(
    {
        "id": f"P{i + 1:03}",
        "phase": (i + 16) % 32 - 16,
        "lag": (0, 350, 0, 1250)[i % 4],
        "offset": 1000,
        "announced": 3000 * i,
        "deadline": 3000 * i + 2000,
        "reverse_ties": bool((i + 1) % 2),
    }
    for i in range(32)
)


def prepare(folder, origin):
    stores, inputs = [], []
    for i, spec in enumerate(PLAN):
        path = folder / f"case-{i:02}"
        path.mkdir()
        store = Merchant(path / "seller.sqlite", second)
        change(store, 1, 900000, origin + 130)
        stores.append(store)
        opening = origin + spec["announced"] // 1000
        fallback = opening + spec["phase"]
        setup = subprocess.run(
            [
                *WORKER,
                "setup",
                str(path),
                str(fallback - 8),
                str(opening),
                "1",
                str(int(spec["reverse_ties"])),
                str(origin + 130),
            ],
            cwd=ROOT,
            stdout=subprocess.PIPE,
            check=True,
            timeout=35,
        )
        inputs.append(json.loads(setup.stdout))
        if (i + 1) % 8 == 0:
            print(i + 1, "browser setups complete", flush=True)
    return stores, inputs


def collect(proc, stores, screens, origin):
    zero = origin * 1000
    armed = None
    jobs = {}
    traces = [[[] for _ in screens] for _ in PLAN]
    active = {}
    closed = {}
    data = b""
    os.set_blocking(proc.stdout.fileno(), False)
    while now() - zero < PLAN[-1]["deadline"] + 500:
        chunk = proc.stdout.read()
        if chunk:
            data += chunk
        t = now() - zero
        i = (t + 250) // 3000
        if 0 <= i < len(PLAN):
            spec = PLAN[i]
            lanes = rotate(screens, i)
            if t < spec["deadline"] + 500:
                if not traces[i][0]:
                    clear(lanes)
                observe(lanes, traces[i], zero)
            if i not in active and t >= spec["announced"] + spec["lag"]:
                change(stores[i], 2, 700000, origin + spec["deadline"] // 1000)
                active[i] = now() - zero
            if i not in closed and t >= spec["deadline"]:
                change(stores[i], 3, 900000, origin + 130)
                closed[i] = now() - zero
        while b"\n" in data:
            line, data = data.split(b"\n", 1)
            row = json.loads(line)
            if "ready" in row:
                armed = row["ready"] - zero
                must(armed < -250, "late cohort setup")
                continue
            g, j = row.pop("group"), row.pop("index")
            must(armed is not None and (g, j) not in jobs, "duplicate worker event")
            until = row.pop("payload_until")
            for key in ("due", "read", "committed"):
                if row[key] is not None:
                    row[key] -= zero
            if until and now() < until:
                must(
                    g == i and g in active and now() - zero < PLAN[g]["deadline"],
                    "dispatch outside slot",
                )
                row["request"] = now() - zero
                rotate(screens, g)[j].send(timeout=460)
                row["accepted"] = now() - zero
            jobs[g, j] = row
        must(proc.poll() in (None, 0), "cohort worker failed")
        time.sleep(0.005 if t >= -300 else 0.05)
    must(
        len(jobs) == 4 * len(PLAN) and proc.wait(timeout=2) == 0,
        "missing worker events",
    )
    clear(screens)
    return jobs, armed, active, closed, traces


def summarize(inputs, jobs, armed, active, closed, traces):
    blocks = []
    files = {r: {"plan": [], "observations": [], "max_gap": GAP} for r in READERS}
    for i, spec in enumerate(PLAN):
        mission = {
            "id": spec["id"],
            "start": active[i],
            "end": spec["deadline"],
            "eligible": True,
            "revoked": None,
        }
        for file in files.values():
            file["plan"].append(mission)
        cases = []
        for j, item in enumerate(inputs[i]):
            data = jobs[i, j]
            must(
                item["closed"] and data["scheduled"] == (item["start"] is not None),
                "reader mismatch",
            )
            expected = spec["announced"] + (
                spec["offset"] if data["scheduled"] else spec["phase"] * 1000
            )
            must(data["due"] == expected, "wrong phase")
            samples = traces[i][j]
            evidence = grade(
                samples=samples, start=active[i], end=spec["deadline"], max_gap=GAP
            )
            cases.append(
                {
                    "arm": item["arm"],
                    "reader": item["reader"],
                    **data,
                    "evidence": evidence,
                }
            )
            files[item["reader"]]["observations"].append(
                {**mission, "arm": item["arm"], "samples": samples}
            )
        blocks.append(
            {**spec, "activated": active[i], "restored": closed[i], "cases": cases}
        )
    paired = {}
    for reader, file in files.items():
        raw = (json.dumps(file, separators=(",", ":")) + "\n").encode()
        summary = compare(raw)
        paired[reader] = {"sha256": hashlib.sha256(raw).hexdigest(), "summary": summary}
        print(reader, summary["eligible_single_timely"], summary["B_minus_A_bounds_pp"])
        publish(ART / f"phase-{reader}.json", raw)
    return {"blocks": blocks, "worker_ready": armed, "paired": paired}


def main():
    ART.mkdir(parents=True, exist_ok=True)

    def mark(status):
        for key in ("calendar", *READERS):
            write(
                ART / f"phase-{key}.json",
                {"status": status, "plan": PLAN, "virtual": True},
            )

    mark("pending")
    try:
        with ExitStack() as exits:
            screens = [exits.enter_context(desktop()) for _ in range(4)]
            for s in screens:
                s.calibrate()
                must(s.templates == screens[0].templates, "unequal templates")
            folder = Path(exits.enter_context(tempfile.TemporaryDirectory()))
            epoch, mono = now(), ms()
            origin = second() + 65
            stores, inputs = prepare(folder, origin)
            setup_exit = now() - origin * 1000
            must(setup_exit < -1500, "late preparation")
            with subprocess.Popen(
                [*WORKER, "cohort", str(folder)],
                cwd=ROOT,
                stdout=subprocess.PIPE,
                bufsize=0,
            ) as proc:
                try:
                    collected = collect(proc, stores, screens, origin)
                finally:
                    if proc.poll() is None:
                        proc.terminate()
            check_drift(epoch, mono)
            result = summarize(inputs, *collected)
            write(
                ART / "phase-calendar.json",
                {
                    "virtual": True,
                    "templates": screens[0].templates,
                    "setup_exited": setup_exit,
                    **result,
                },
            )
    except BaseException:
        mark("aborted")
        raise


if __name__ == "__main__":
    main()
