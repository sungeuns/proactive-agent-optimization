"""Replay shared refresh with static recipients and five missing-event phases."""

import argparse
import json
from collections import Counter
from pathlib import Path

from .fresh_history import STARTS, calendar, read, require

OUT = Path(__file__).resolve().parents[1] / "results/fresh-history-follow.json"
SIZES = (1, 2, 5, 10, 100)
NAMES = ("drop", "third", "group", "backup", "calendar", "group_down", "backup_down")


def empty():
    return {
        "density": {
            k: Counter({str(n): 0 for n in SIZES}) for k in ("changed", "down")
        },
        "phases": [
            {k: Counter(public=0, private=0, found=0, first=0, run=0) for k in NAMES}
            for _ in range(5)
        ],
        "eligible": 0,
    }


def group(watches, report):
    # The data for the whole window are also used to calculate scoring boundaries.
    # Policies can read only earlier or same-day observations and signals.
    days = [[] for _ in range(28)]
    n = len(watches)
    first = [28] * n
    last = [28] * n
    for i, (price, observations) in enumerate(watches):
        ceiling = price * 95 // 100
        previous = price
        for pos, (d, p) in enumerate(observations, 1):
            good = p <= ceiling
            if good and first[i] == 28:
                first[i] = d
                report["eligible"] += 1
            if not good and first[i] < d and last[i] == 28:
                last[i] = d
            days[d].append((i, good, p < previous, p != previous, pos % 3 == 0))
            previous = p
    prior = [{name: set() for name in NAMES} for _ in range(5)]
    for d, points in enumerate(days):
        if not points:
            continue
        down = any(r[2] for r in points)
        changed = any(r[3] for r in points)
        if changed:
            active = [i for i, t in enumerate(first) if t >= d]
            for size in SIZES:
                cost = len({i % size for i in active})
                report["density"]["changed"][str(size)] += cost
                if down:
                    report["density"]["down"][str(size)] += cost
        for phase, stats in enumerate(report["phases"]):
            awake = d % 5 != phase
            for key in NAMES:
                done = prior[phase][key]
                if len(done) == n:
                    continue
                bundled = key in ("group", "backup", "group_down", "backup_down")
                if bundled:
                    if not (
                        (awake and (down if key.endswith("_down") else changed))
                        or (key.startswith("backup") and (d + 1) % 3 == 0)
                    ):
                        continue
                    stats[key]["public"] += 1
                for i, good, dropped, _, third in points:
                    if i in done:
                        continue
                    if not bundled and not (
                        (awake and dropped)
                        or (key == "third" and third)
                        or (key == "calendar" and (d + 1) % 3 == 0)
                    ):
                        continue
                    if not bundled or good:
                        stats[key]["private"] += 1
                    if good:
                        done.add(i)
                        stats[key].update(
                            found=1, first=int(first[i] == d), run=int(d < last[i])
                        )


def compute(archive):
    _, data = read(archive)
    result = empty()
    for start in STARTS:
        for store in calendar(data, start, False).values():
            whole = [store[i] for i in sorted(store)]
            for i in range(0, len(whole), 100):
                group(whole[i : i + 100], result)
    return result


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--archive", type=Path)
    args = cli.parse_args()
    data = json.loads(OUT.read_bytes())
    if args.archive:
        require(compute(args.archive) == data)
    print(data["density"])
    for k in NAMES:
        print(
            k,
            {
                field: sum(r[k][field] for r in data["phases"])
                for field in data["phases"][0][k]
            },
        )


if __name__ == "__main__":
    main()
