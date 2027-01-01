"""Post hoc sensitivity. Shift the same budget pattern through every position in the queue."""

import json
import sys
from collections import Counter

from . import catch_renew_floor as study
from .catch_renew_floor import MS, STOP, N, need, same

OUT = study.OUT.with_name("catch-renew-floor-rotation.json")


def credits(times, service, priority, targets):
    # Reapply the observed order of costs, including overhead between successive jobs.
    # A deferred negative can only enter after the last priority request.
    delay = 450 * MS
    need(times[-1] < delay)
    urgent = sorted(priority)
    others = [
        i
        for i in range(min(len(service) + len(urgent), len(times)))
        if i not in priority
    ]
    late = [(times[i] + delay, i) for i in others]
    jobs = [(times[i], i) for i in urgent] + late
    stop = good = added = 0
    for (arrival, i), (gap, duration) in zip(jobs, service, strict=False):
        stop = max(arrival, stop) + gap + duration
        if stop >= STOP:
            break
        if i in targets:
            if i in priority:
                good += 1
            else:
                added += 1
    return good, good + added


def rotate(row, rep):
    caps, _ = study.population("rare", rep)
    targets = [i for i, c in enumerate(caps) if c >= 99000]
    times = [x[2] for x in row["requests"]]
    need(len(targets) == 20 and len(times) == N)
    jobs = row["work"]
    service = []
    last = 0
    for i, _, start, _, end, *_ in jobs:
        gap = start - max(last, times[i])
        need(gap >= 0)
        service.append((gap, end - start))
        last = end
    need(last >= STOP)
    capacity = sum(j[4] < STOP for j in jobs)
    need(
        credits(times, service, set(range(N)), set(targets))[0]
        == sum(j[-1] for j in jobs)
    )
    counts = Counter()
    scores = []
    for shift in range(N):
        moved = [(i + shift) % N for i in targets]
        plain = sum(i < capacity for i in moved)
        counts[plain] += 1
        scores.append(plain)
    need(sum(scores) == capacity * len(targets))
    results = []
    for known in (20, 19, 15, 10, 0):
        lo = N
        total = delayed = loss = full = 0
        for shift, plain in enumerate(scores):
            moved = [(i + shift) % N for i in targets]
            strong, soft = credits(times, service, set(moved[:known]), set(moved))
            total += strong
            delayed += soft
            lo = min(lo, strong)
            loss += strong < plain
            full += strong == len(moved)
        results.append(
            {
                "priority": known,
                "floor": total,
                "defer": delayed,
                "worst": lo,
                "losing": loss,
                "perfect": full,
            }
        )
    return {
        "shop": rep,
        "format": row["fmt"],
        "paidSlots": capacity,
        "rotations": N,
        "eligible": N * len(targets),
        "directHits": sum(scores),
        "directHistogram": dict(sorted((str(k), n) for k, n in counts.items())),
        "tests": results,
    }


def report():
    out = []
    for rep, m in enumerate(study.PINS):
        meta = study.read(m)
        study.audit(meta, rep)
        for row in meta["runs"]:
            if (row["scene"], row["arm"]) == ("rare", "unit"):
                out.append(rotate(row, rep))
    need(len(out) == 4)
    return {"sources": study.PINS, "matchedTraces": out}


def main():
    data = report()
    if sys.argv[1:] == ["--write"]:
        OUT.write_text(json.dumps(data, indent=2) + "\n")
    same(json.loads(OUT.read_bytes()), data, "rotation mismatch")
    print(
        "Replayed",
        sum(x["rotations"] for x in data["matchedTraces"]),
        "placements on four measured schedules",
    )


if __name__ == "__main__":
    main()
