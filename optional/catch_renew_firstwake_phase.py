"""Rotate poll offsets and exhaust zero, one or two missing edges in each measured shop."""

import json
from itertools import combinations
from math import ceil

from . import catch_renew_firstwake as experiment

OUT = experiment.OUT.with_name("catch-renew-firstwake-phase.json")
pulse = experiment.pulse
need = pulse.need
PERIODS = [1000, 1500, 2000, 3000, 4000, 6000, 9000, 12000]


def simulate(stop, windows, clocks, messages, lag):
    """Cart snapshot at request start. A fully serial reader incurs lag even on a miss."""
    queue = sorted([(t, "clock") for t in clocks] + [(t, "update") for t in messages])
    prior = 105000
    busy = last = None
    attempts = late = 0
    first = set()
    for i, (due, cause) in enumerate(queue):
        at = max(due, busy or due)
        if at >= stop:
            break
        if cause == "clock" and any(
            other == "clock" and t <= at for t, other in queue[i + 1 :]
        ):
            # Only the last of several overdue alarms checks the current state.
            continue
        if pulse.merge({"at": at, "due": due, "cause": cause}, last):
            continue
        attempts += 1
        last = at
        busy = at + lag
        for key, (start, cut) in windows.items():
            if start <= at < cut:
                if prior > 100000:
                    if busy < min(stop, cut):
                        first.add(key)
                    else:
                        late += 1
                prior = 100000
                break
        else:
            prior = 105000
    return len(first), late, attempts


def aggregate(rows):
    need(rows and all(0 <= row[0] <= 7 for row in rows))
    return {
        "runs": len(rows),
        "eligible": len(rows) * 7,
        "allSeven": sum(r[0] == 7 for r in rows),
        **{
            k: {"sum": sum(c), "min": min(c), "max": max(c)}
            for k, c in zip(
                ("shown", "late", "cart"), zip(*rows, strict=True), strict=True
            )
        },
    }


def compare(shops, lag):
    poll = {str(period): [] for period in PERIODS}
    lost = {str(k): {m: [] for m in experiment.a.WIRES} for k in range(3)}
    for shop in shops:
        start = shop["start"]
        stop = start + 108000
        plan, windows, _ = experiment.truth(shop, shop["versions"]["timezone"])
        for period in PERIODS:
            for offset in range(0, period, 100):
                poll[str(period)].append(
                    simulate(
                        stop, windows, range(start + offset, stop, period), [], lag
                    )
                )
        signals = [
            c[k]
            for c in shop["cases"]
            if c["case"] != "cancel"
            for k in ("saved", "restored")
        ]
        need(len(set(signals)) == 16)
        timers = {
            "stream": [],
            "mixed": pulse.alarms(plan, "trial"),
            "guard": pulse.alarms(plan, "trial", backup=True),
        }
        for k in range(3):
            for remove in combinations(signals, k):
                keep = [t for t in signals if t not in remove]
                for m, checks in timers.items():
                    lost[str(k)][m].append(simulate(stop, windows, checks, keep, lag))
    return {
        "lagMs": lag,
        "periodMs": {p: aggregate(rows) for p, rows in poll.items()},
        "lost": {
            k: {m: aggregate(r) for m, r in variants.items()}
            for k, variants in lost.items()
        },
    }


def replay():
    source = experiment.frozen()
    experiment.summarize(source)
    lags = sorted(
        e["screen"]["shown"] - e["sent"]
        for shop in source["stores"]
        for log in shop["clients"].values()
        for e in log["events"]
        if "shown" in e.get("screen", {})
    )
    return {
        "source": experiment.PIN,
        "observations": len(lags),
        "scenarios": {
            str(p): compare(source["stores"], lags[ceil(p * len(lags) / 100) - 1])
            for p in (50, 90, 100)
        },
    }


def check():
    result = replay()
    need(result == json.loads(OUT.read_bytes()))
    return result


if __name__ == "__main__":
    print(json.dumps(check()["scenarios"]["90"]["lost"]["2"]))
