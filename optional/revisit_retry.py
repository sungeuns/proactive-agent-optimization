"""Analytic counterfactual. One unchanged price sheet, two measured products."""

import argparse
import hashlib
import json
from bisect import bisect_left

from tools.lead_reader import require

from . import revisit_woo as woo

REPORT = woo.REPORT.with_name("revisit-retry.json")
IDS = ("11", "13")
LAG = 200
SCHEDULES = {
    "second": list(range(60)),
    "five": list(range(0, 60, 5)),
    "five_last": [*range(0, 60, 5), 59],
    "ten": list(range(0, 60, 10)),
    "ten_last": [*range(0, 60, 10), 59],
    "balanced": [0, 9, 17, 26, 34, 43, 51],
    "doubling": [0, 1, 3, 7, 15, 31, 59],
    "six_probes": [0, 12, 24, 36, 48, 59],
    "last_only": [0, 59],
    "skip": [0],
}


def observations(source):
    data = json.loads(source)
    woo.grade(data)
    phases = data["phases"]
    public = woo.catalog("shipping", phases["shipping"]["copy"])
    output = {}
    for key in IDS:
        old, restored, failed, closed = [
            phases[p]["checks"][key]["row"]
            for p in ("sale", "shipping", "fee", "before_again")
        ]
        require(old["total"] > woo.LIMIT >= restored["total"])
        require(failed["total"] > woo.LIMIT and closed["total"] > woo.LIMIT)
        require(
            public[key] == restored
            and failed == restored | {"fee": 2200, "total": restored["total"] + 2200}
        )
        output[key] = {
            "previous": old["total"],
            "with_fee": failed["total"],
            "recovered": restored["total"],
            "closed": closed["total"],
        }
    return output


def outcome(schedule, start_ms, end_ms):
    """Cart amount sampled at launch. A result at or after the change is useless."""
    require(0 < start_ms < end_ms <= 60_000)
    i = bisect_left(schedule, start_ms)
    attempts = bisect_left(schedule, end_ms)
    if i >= attempts or schedule[i] + LAG >= end_ms:
        return attempts, None
    return i + 1, schedule[i] + LAG - start_ms


def summary(schedule, intervals, count, tick=1000):
    outcomes = [outcome(schedule, start * tick, end * tick) for start, end in intervals]
    delays = [d for _, d in outcomes if d is not None]
    carts = sum(c for c, _ in outcomes) * count
    return {
        "windows": len(outcomes),
        "hits": len(delays),
        "missed": len(outcomes) - len(delays),
        "total_carts": carts,
        "mean_carts": round(carts / len(outcomes), 3),
        "max_wait_ms_if_hit": max(delays, default=None),
        "mean_wait_ms_if_hit": round(sum(delays) / len(delays), 3) if delays else None,
        "longest_missed_ms": max(
            (
                (b - a) * tick
                for (a, b), (_, d) in zip(intervals, outcomes, strict=True)
                if d is None
            ),
            default=0,
        ),
    }


def replay():
    source = woo.REPORT.read_bytes()
    costs = observations(source)
    n = len(costs)
    windows = [(a, b) for a in range(1, 60) for b in range(a + 1, 61)]
    policies = {}
    for name, ticks in SCHEDULES.items():
        schedule = [t * 1000 for t in ticks]
        policies[name] = {
            "seconds": ticks,
            "no_recovery_carts": len(schedule) * n,
            "unchanged_until_60": summary(schedule, [(a, 60) for a in range(1, 60)], n),
            "unknown_end": summary(schedule, windows, n),
            "one_second": summary(schedule, [(a, a + 1) for a in range(1, 60)], n),
            "one_second_offset": summary(
                schedule, [(a, a + 10) for a in range(1, 591)], n, tick=100
            ),
            "last_second_hit": outcome(schedule, 59_000, 60_000)[1] is not None,
            "final_half_second_hit": outcome(schedule, 59_500, 60_000)[1] is not None,
        }
    return {
        "source_sha256": hashlib.sha256(source).hexdigest(),
        "totals": costs,
        "lag_ms": LAG,
        "policies": policies,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    result = replay()
    if parser.parse_args().write:
        REPORT.write_text(json.dumps(result, indent=1) + "\n")
    require(result == json.loads(REPORT.read_bytes()))
    for name, r in result["policies"].items():
        print(
            name,
            r["no_recovery_carts"],
            r["unchanged_until_60"]["hits"],
            r["unchanged_until_60"]["mean_carts"],
            r["unknown_end"]["hits"],
            r["one_second"]["hits"],
            r["unknown_end"]["max_wait_ms_if_hit"],
            r["unknown_end"]["longest_missed_ms"],
            r["one_second_offset"]["hits"],
        )
