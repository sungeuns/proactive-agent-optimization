"""Measure visibility around a D-Bus close racing the resumption of delivery."""

import time

from optional.native_display import ms, must
from optional.native_trials import GAP, check_drift, clear, observe, rotate
from optional.native_worker import now
from pilot.display import grade

DELAYS = (-100, 0, 30, 100)


def trial(screens):
    clear(screens)
    for s in screens:
        s.pause(True)
    epoch, monotonic = now(), ms()
    zero = epoch + 120
    rows = [{"delay": d, "samples": []} for d in DELAYS]
    traces = [r["samples"] for r in rows]
    ids = []

    def close(i):
        rows[i]["close_start"] = now() - zero
        screens[i].close(ids[i])
        rows[i]["close_reply"] = now() - zero

    while now() - zero < 1050:
        observe(screens, traces, zero)
        t = now() - zero
        if not ids and t >= 80:
            for row, screen in zip(rows, screens, strict=True):
                ids.append(screen.send(timeout=300))
                row["accepted"] = now() - zero
        if t >= 400 and "close_start" not in rows[0]:
            close(0)
        if t >= 500 and "resumed" not in rows[0]:
            for i, screen in enumerate(screens):
                rows[i]["resume_start"] = now() - zero
                screen.pause(False)
                rows[i]["resumed"] = now() - zero
                if i == 1:
                    close(i)
        for i in (2, 3):
            row = rows[i]
            if (
                "resumed" in row
                and "close_start" not in row
                and now() - zero >= row["resumed"] + row["delay"]
            ):
                close(i)
        time.sleep(0.002)
    check_drift(epoch, monotonic)
    clear(screens)
    window = {"start": 0, "end": 900, "revoked": 300, "max_gap": GAP}
    for row in rows:
        must(
            row["accepted"] < 300 and "close_reply" in row and "resumed" in row,
            "missed recall setup",
        )
        row["evidence"] = grade(samples=row["samples"], **window)
    return {"window": window, "cases": rows}


def run(screens, rounds):
    blocks = []
    for i in range(rounds):
        block = trial(rotate(screens, i))
        print(i + 1, *(c["evidence"]["outcome"] for c in block["cases"]), flush=True)
        blocks.append(block)
    return {"blocks": blocks}
