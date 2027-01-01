"""Exhaustive *model* of phase, quote budgets and publication lag, anchored to the two lab windows."""

import argparse
import json

from tools.sale_times import require

from . import unsignalled_live as live

OUT = live.OUT.with_name("unsignalled-sweep.json")
MODES = ("unit", "plain", "schema", "line", "template", "direct")
PERIODS = (7, 15, 30, 45, 60)
DELAYS = (0, 7, 30, 60)
BUDGETS = (2, 3, 4, 5, 6, 7, 30)
PRICES = (111000, 97500, 97500, 97500, 111000, 97500, 97500, 111000)


def simulate(table, mode, period, phase, limit, lag, *, latency=1000):
    require(1 <= phase <= period and period in PERIODS)
    require(mode in MODES and limit in BUDGETS and lag in DELAYS)
    sent = set()
    used = stale = 0
    last_view = under = None
    for sec in [0, *range(phase, 179, period)]:
        if used == limit or len(sent) == 2:
            break
        moment = sec * 1000
        page = max(
            j
            for j, (_, _, published, _) in enumerate(table)
            if j == 0 or published + lag * 1000 <= moment
        )
        cost = table[page][3]
        key = PRICES[page] if mode == "unit" else (PRICES[page], cost)
        explicit = mode == "template" or (mode in ("line", "schema") and page != 3)
        if under is None or mode == "direct":
            ask = True
        elif explicit:
            ask = under != (cost <= 100000)
        else:
            ask = key != last_view
        if not ask:
            last_view = key
            continue
        used += 1
        # If a visit coincides with a change, count the attempt and discard
        # uncertain evidence. No privileged feedback from the next stage.
        confirmed = [
            j
            for j, (start, end, _, _) in enumerate(table)
            if start <= moment and moment + latency < end
        ]
        if not confirmed:
            continue
        last_view = key
        (active,) = confirmed
        stale += int(active != page and mode != "direct")
        now = table[active][3] <= 100000
        if now and under is False:
            sent.add(active)
        under = now
    require(used <= limit and sent <= {2, 6})
    return [int(2 in sent), int(6 in sent), used, stale]


def simulate_all(data):
    live.check_changes(data)
    steps = data["changes"]
    zero = data["origin"]
    table = [
        (
            s["confirmed"] - zero,
            steps[n + 1]["began"] - zero if n < 7 else 179000,
            s["published"] - zero,
            s["actual"]["total"],
        )
        for n, s in enumerate(steps)
    ]
    rows = []
    for lag in DELAYS:
        for n in PERIODS:
            for cap in BUDGETS:
                for mode in MODES:
                    tests = [
                        simulate(table, mode, n, phase, cap, lag)
                        for phase in range(1, n + 1)
                    ]
                    both = sum(a * b for a, b, _, _ in tests)
                    totals = [sum(col) for col in zip(*tests, strict=True)]
                    rows.append([lag, n, cap, mode, both, *totals])
    return {
        "intervals": [list(c) for c in table],
        "latency_ms": 1000,
        "columns": [
            "lag",
            "period",
            "cap",
            "mode",
            "both",
            "first",
            "second",
            "quotes",
            "older",
        ],
        "rows": rows,
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--write", action="store_true")
    data = simulate_all(json.loads(live.OUT.read_bytes()))
    if cli.parse_args().write:
        OUT.write_text(json.dumps(data, separators=(",", ":")) + "\n")
    require(data == json.loads(OUT.read_bytes()))
    for row in data["rows"]:
        if row[0] in (0, 30, 60) and row[1] in (7, 30, 60) and row[2] in (4, 7):
            print(*row)
