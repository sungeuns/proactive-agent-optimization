"""Enumerate every second of an artificial hour. No observed customer probabilities."""

import argparse
import json

from tools import agenda
from tools.sale_times import require

from .agenda_live import REPORT

OUT = REPORT.with_name("agenda-phase.json")
DURATIONS = (15, 60, 300, 900, 1800)
DRIFT = (-300, 0, 300)
BUDGETS = (1, 2)
SLOTS = range(5, 3605)
BASE = 1900000000
RESERVE = 6
NAMES = ("fixed", "hint", "job", "both")


def scenario(start, duration, shift, budget, how, delay):
    """One correction two seconds after signup. Only a fresh read can see that change."""
    grant = {
        "reads": budget + 1,
        "cadence": 3600 // (budget + 1),
        "interval": 1,
        "until": BASE + 7200,
    }
    at = BASE + start
    first = at + shift
    hinted = how in ("hint", "both")
    queued = how in ("job", "both")
    # An initial estimate before registration is not a usable future announcement.
    old = first if first > BASE else None
    wake = at + delay + 1 if queued and delay < duration else None
    due = agenda.plan(grant, BASE * 1000, 1, old if hinted else None)
    if how == "job":
        due = None
    reads = 0
    for i in range(1, budget + 1):
        if wake is not None and (due is None or wake * 1000 <= due):
            due = wake * 1000
            wake = None
        if due is None:
            break
        read = due // 1000
        reads += 1
        if at <= read < at + duration:
            return (int(read <= at + duration - RESERVE), reads, 1)
        # Once the offer has closed no subsequent read can recover it.
        hint = at if hinted and read < at else None
        due = agenda.plan(grant, due, i + 1, hint)
    return (0, reads, 0)


def build():
    rows = []
    for budget in BUDGETS:
        for duration in DURATIONS:
            # A blind read at one second covers at most this many possible start times.
            cap = min(len(SLOTS), budget * (duration - RESERVE + 1))
            for shift in DRIFT:
                for delay in (0, duration):
                    data = {
                        "budget": budget,
                        "duration": duration,
                        "shift": shift,
                        "delay": delay,
                        "bound": cap,
                    }
                    for how in NAMES:
                        result = [
                            scenario(start, duration, shift, budget, how, delay)
                            for start in SLOTS
                        ]
                        data[how] = [sum(x) for x in zip(*result, strict=True)]
                    rows.append(data)
    return rows


def verify(rows):
    require(len(rows) == 60)
    cells = set()
    for r in rows:
        n, s, drift, delay = [r[k] for k in ("budget", "duration", "shift", "delay")]
        require(n in BUDGETS and s in DURATIONS and drift in DRIFT and delay in (0, s))
        cells.add((n, s, drift, delay))
        for k in NAMES:
            hits, reads, carts = r[k]
            require(
                0 <= hits <= carts <= len(SLOTS) and carts <= reads <= n * len(SLOTS)
            )
        require(r["fixed"][0] <= r["bound"] == min(len(SLOTS), n * (s - RESERVE + 1)))
        if not drift:
            require(r["hint"][0] == len(SLOTS))
        if delay:
            require(r["job"] == [0, 0, 0] and r["hint"] == r["both"])
        else:
            require(r["job"] == [len(SLOTS)] * 3)
    require(len(cells) == len(rows))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--write", action="store_true")
    args = cli.parse_args()
    results = build()
    verify(results)
    if args.write:
        OUT.write_text(json.dumps(results, indent=2) + "\n")
    else:
        require(results == json.loads(OUT.read_bytes()))
    for row in results:
        if row["budget"] == 2 and not row["delay"]:
            print(
                row["duration"], row["shift"], row["bound"], [row[k][0] for k in NAMES]
            )
