"""Test phase dependence over the measured Woo merchant clocks, without forecasting screens."""

import argparse
import json
from itertools import product

from tools.sale_times import require

from . import bell_check
from . import bell_live as live

OUT = live.ROOT / "results/bell-offset.json"
MODES = ("recover", "echo")
PERIODS = (5, 10, 15, 20, 30, 45, 60)
LATENCIES = (500, 1000, 2000)


def replay(data, mode, period, phase, latency):
    """Only the first restoration event is dropped. A cart started across an edit fails."""
    require(mode in MODES and 1 <= phase <= period and latency in LATENCIES)
    start = data["origin"]
    # Versions visible to the seller are independent of alerts already sent.
    public = data["public"]
    events = [(p["release"], n) for n, p in enumerate(public) if n not in (0, 3)]
    packets = 0
    for t in range(phase, 121, period):
        at = start + t * 1000
        k = -1
        if mode == "echo":
            k = max(i for i, p in enumerate(public) if p["release"] <= at)
            if public[k]["total"]["expires"] <= at:
                continue
            packets += 1
        events.append((at, k))
    at_last = start
    used = 1
    seen = -1
    side = False
    hit = []
    changes = data["changes"]
    for at, k in sorted(events):
        if used >= 4 or len(hit) >= 2:
            break
        if k < 0:
            if not side:
                continue
        else:
            record = public[k]["total"]
            if seen >= k or at >= record["expires"]:
                continue
            if (record["total"] <= 100000) == side:
                seen = k
                continue
        if at - at_last < 2000:
            continue
        if k >= 0:
            seen = k
        used += 1
        at_last = at
        if k >= 0 and at + latency >= record["expires"]:
            continue
        index = max(i for i, p in enumerate(changes) if p["confirmed"] <= at)
        if index + 1 < len(changes) and changes[index + 1]["began"] <= at + latency:
            continue
        inside = changes[index]["actual"]["total"] <= 100000
        if not side and inside:
            hit.append(index)
        side = inside
    return [int(hit == [2, 4]), used, packets]


def run():
    rows = []
    for case in range(4):
        data = json.loads(live.path(case).read_bytes())
        bell_check.verify(data, case)
        for mode, period, latency in product(MODES, PERIODS, LATENCIES):
            outcomes = [
                replay(data, mode, period, p, latency) for p in range(1, period + 1)
            ]
            rows.append(
                [
                    case,
                    mode,
                    period,
                    latency,
                    *[sum(x) for x in zip(*outcomes, strict=True)],
                ]
            )
    return {
        "columns": [
            "store",
            "policy",
            "period",
            "latency",
            "both",
            "carts",
            "extra_lines",
        ],
        "rows": rows,
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--write", action="store_true")
    result = run()
    if cli.parse_args().write:
        OUT.write_text(json.dumps(result, separators=(",", ":")) + "\n")
    require(json.loads(OUT.read_bytes()) == result)
    for r in result["rows"]:
        if r[3] == 1000 and r[2] in (15, 30, 60):
            print(*r)
