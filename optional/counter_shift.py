"""Shift personal schedules over measured fixed merchant updates. No screen extrapolation."""

import argparse
import json
from itertools import product

from tools.sale_times import require

from . import counter_check as evidence
from . import counter_live as live

OUT = live.OUT.with_name("counter-shift.json")
PERIODS = (7, 15, 30, 45, 60)
LATENCIES = (500, 1000, 2000)


def replay(data, method, step, phase, budget, latency):
    require(1 <= phase <= step)
    under = None
    used = 0
    hits = []
    views = 0
    epoch = data["origin"]
    for tick in [0, *range(phase, 121, step)]:
        if used >= budget or len(hits) >= 2:
            break
        start = epoch + tick * 1000
        views += 1
        ask = under is None or method == "direct"
        if method in live.JOBS:
            quote = [
                q["quote"]
                for q in data["jobs"][method]
                if q["saved"] <= start < q["quote"]["expires"]
            ]
            require(quote)
            ask |= (quote[-1]["values"][-1] <= 100000) != under
        if not ask:
            continue
        used += 1
        for i, s in enumerate(data["changes"]):
            right = data["changes"][i + 1]["began"] if i < 4 else epoch + live.LIMIT
            if s["confirmed"] <= start and start + latency < right:
                sale = s["actual"]["total"] <= 100000
                if sale and under is False:
                    hits.append(i)
                under = sale
                break
    require(len(set(hits)) == len(hits) and used <= budget)
    return [int(1 in hits), int(3 in hits), int(len(hits) == 2), used, views]


def experiment():
    rows = []
    for short in [False, True]:
        data = json.loads((live.SHORT_OUT if short else live.OUT).read_bytes())
        evidence.verify(data, short=short)
        for step, latency, mode in product(PERIODS, LATENCIES, live.MODES):
            calls = [
                replay(
                    data,
                    "direct" if mode == "ample" else mode,
                    step,
                    x,
                    18 if mode == "ample" else 4,
                    latency,
                )
                for x in range(1, step + 1)
            ]
            rows.append(
                [
                    int(short),
                    step,
                    latency,
                    mode,
                    *[sum(c) for c in zip(*calls, strict=True)],
                ]
            )
    return {
        "columns": [
            "short",
            "period",
            "latency",
            "mode",
            "first",
            "second",
            "both",
            "carts",
            "visits",
        ],
        "rows": rows,
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--write", action="store_true")
    result = experiment()
    if cli.parse_args().write:
        OUT.write_bytes(live.c.compact(result) + b"\n")
    require(result == json.loads(OUT.read_bytes()))
    for r in result["rows"]:
        if r[2] == 1000 and r[1] in (7, 15, 30):
            print(*r)
