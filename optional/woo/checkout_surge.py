"""Replay a 100-cart service trace with synthetic arrivals and merchant deadlines."""

import argparse
import hashlib
import heapq
import json
import random
from collections import deque
from pathlib import Path
from statistics import median_low

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "results/woo-cohort.json"
REPORT = ROOT / "results/checkout-surge.json"
SECOND = 1_000_000
MARGIN = SECOND // 2
SIZES = (1, 2, 5, 10, 30)
SIGNALS = ("exact", "missing", "half", "urgent_missing", "swapped")
ORDERS = ("shuffled", "short_first", "long_first")
POLICIES = (
    "fifo",
    "edf",
    "fifo_expire",
    "edf_expire",
    "fifo_guard",
    "edf_guard",
    "tagged_slots",
)
SEEDS = range(3100, 3132)


def schedule(arrivals, advertised, service, workers, policy, prior):
    """Non-preemptive queue. No true deadline or next service cost enters a choice."""
    if (
        policy not in POLICIES
        or len(arrivals) != len(service)
        or len(arrivals) != len(advertised)
        or workers <= 0
        or prior <= 0
        or any(x <= 0 for x in service)
    ):
        raise ValueError("invalid checkout replay")
    keep_slots = policy == "tagged_slots"
    earliest = policy.startswith("edf") or keep_slots
    skip = policy.endswith(("_expire", "_guard"))
    # At least one microsecond must elapse for every started check.
    reserve = MARGIN + (prior if policy.endswith("_guard") else 1)
    free = [0] * workers
    priority = []
    fallback = deque()
    slots = deque()
    future = sorted((t, i) for i, t in enumerate(arrivals))
    completed = [None] * len(arrivals)
    clock = next_arrival = calls = 0
    while slots or next_arrival < len(future):
        clock = max(clock, heapq.heappop(free))
        if not slots:
            clock = max(clock, future[next_arrival][0])
        while next_arrival < len(future) and future[next_arrival][0] <= clock:
            at, i = future[next_arrival]
            due = advertised[i] if earliest else None
            slots.append(due is not None)
            if due is None:
                fallback.append(i)
            else:
                heapq.heappush(priority, (due, at, i))
            next_arrival += 1
        # Only tagged_slots restricts priority to the tagged FIFO positions.
        tagged = slots.popleft()
        use_priority = tagged if keep_slots else bool(priority)
        i = heapq.heappop(priority)[2] if use_priority else fallback.popleft()
        due = advertised[i]
        if skip and due is not None and clock + reserve > due:
            heapq.heappush(free, clock)
        else:
            finish = clock + service[calls]
            calls += 1
            completed[i] = finish
            heapq.heappush(free, finish)
    return completed


def timely(completed, truth):
    return {
        i
        for i, (finish, due) in enumerate(zip(completed, truth, strict=True))
        if finish is not None and finish + MARGIN <= due
    }


def service_order(row, total):
    """Recover effective per-worker service from observed start and finish pairs."""
    if row["total"] != total:
        raise ValueError("unexpected guest total")
    pairs = sorted(
        zip(row["started_us"], row["done_us"], strict=True), key=lambda pair: pair[0]
    )
    if len(pairs) != 100 or any(
        type(start) is not int or type(end) is not int or start < 0 or end <= start
        for start, end in pairs
    ):
        raise ValueError("need 100 measured positive durations")
    origin = pairs[0][0]
    return [end - start for start, end in pairs], [end - origin for _, end in pairs]


def trace(data):
    if data["readers"] != 100 or data["workers"] != 6:
        raise ValueError("unexpected cohort size or worker count")
    trial = data["trials"][0]
    if len(trial["samples"]) < 23:
        raise ValueError("need a complete fresh-cart wave at step 22")
    enrollment, sale = (trial["samples"][i] for i in (0, 22))
    if (trial["amount"], enrollment["step"], sale["step"]) != (100000, 0, 22):
        raise ValueError("need enrollment and first eligible checks")
    if sale["estimate"]["decision"] != "recorded" or sale["estimate"]["active"] != 100:
        raise ValueError("need 100 qualifying independent users")
    base, first = service_order(enrollment["estimate"], 140000)
    service, observed = service_order(sale["estimate"], 90000)
    stamp = json.dumps([base, first, service, observed], separators=(",", ":"))
    return {
        "workers": data["workers"],
        "prior": median_low(base),
        "enrollment_span": max(first),
        "service": service,
        "observed": observed,
        "sha256": hashlib.sha256(stamp.encode()).hexdigest(),
    }


def groups(order, seed):
    indexes = list(range(100))
    rng = random.Random(seed)
    if order == "long_first":
        indexes.reverse()
    elif order == "shuffled":
        rng.shuffle(indexes)
    elif order != "short_first":
        raise ValueError("unexpected order")
    short = set(indexes[:50])
    hidden = set(rng.sample(indexes[:50], 25) + rng.sample(indexes[50:], 25))
    return short, hidden


def readings(signal, truth, short, hidden, early, late):
    if signal == "exact":
        return list(truth)
    if signal == "missing":
        return [None] * len(truth)
    if signal == "swapped":
        return [late if i in short else early for i in range(len(truth))]
    if signal not in ("half", "urgent_missing"):
        raise ValueError("unexpected deadline coverage")
    missing = hidden if signal == "half" else short
    return [None if i in missing else t for i, t in enumerate(truth)]


def score(trace, arrivals, report, truth, short):
    """True cutoffs are used for scoring only, never for skipping or prioritizing."""
    missing = {i for i, tag in enumerate(report) if tag is None}
    out = {}
    for policy in POLICIES:
        done = schedule(
            arrivals, report, trace["service"], trace["workers"], policy, trace["prior"]
        )
        hit = timely(done, truth)
        if policy == "fifo":
            control = hit
            fifo = done
        elif policy == "tagged_slots" and any(done[i] != fifo[i] for i in missing):
            raise RuntimeError("untagged check moved from its FIFO slot")
        out[policy] = {
            "calls": len(done) - done.count(None),
            "timely": len(hit),
            "urgent": len(hit & short),
            "untagged": len(hit & missing),
            "gained": len(hit - control),
            "lost": len(control - hit),
        }
    return out


def mix(trace, early, late, spread, order, signal):
    arrivals = [i * spread // 99 for i in range(100)]
    seeds = SEEDS if order == "shuffled" else (SEEDS[0],)
    results = {}
    for seed in seeds:
        short, hidden = groups(order, seed)
        truth = [early if i in short else late for i in range(100)]
        report = readings(signal, truth, short, hidden, early, late)
        row = score(trace, arrivals, report, truth, short)
        for key, values in row.items():
            dest = results.setdefault(key, {})
            for field, n in values.items():
                dest[field] = dest.get(field, 0) + n
    return {"bursts": len(seeds), "policies": results}


def run(data):
    sample = trace(data)
    now = [0] * 100
    replay = schedule(
        now, [None] * 100, sample["service"], sample["workers"], "fifo", sample["prior"]
    )
    span = sample["enrollment_span"]
    windows = {
        "2s_10s": (2 * SECOND, 10 * SECOND),
        "5s_30s": (5 * SECOND, 30 * SECOND),
        "relative": (MARGIN + span // 4, MARGIN + span),
    }
    equal = {}
    for seconds in SIZES:
        truth = [seconds * SECOND] * 100
        equal[str(seconds)] = {
            "observed_with_margin": len(timely(sample["observed"], truth)),
            "policies": score(sample, now, truth, truth, set()),
        }
    mixed = {}
    for name, (early, late) in windows.items():
        mixed[name] = {"cutoffs_us": [early, late]}
        for kind, gap in (("burst", 0), ("spread", (early - MARGIN) // 2)):
            mixed[name][kind] = {
                "spread_us": gap,
                "groups": {
                    order: {
                        signal: mix(sample, early, late, gap, order, signal)
                        for signal in SIGNALS
                    }
                    for order in ORDERS
                },
            }
    return {
        "timing": {
            "workers": sample["workers"],
            "readers": len(replay),
            "timing_sha256": sample["sha256"],
            "margin_us": MARGIN,
            "prior_median_low_us": sample["prior"],
            "sale_median_low_us": median_low(sample["service"]),
            "enrollment_span_us": span,
            "observed_span_us": max(sample["observed"]),
            "replay_span_us": max(replay),
            "max_rank_error_us": max(
                abs(measured - simulated)
                for measured, simulated in zip(
                    sorted(sample["observed"]), sorted(replay), strict=True
                )
            ),
        },
        "equal_windows": equal,
        "mixed": mixed,
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--save", action="store_true")
    p.add_argument(
        "--preview", type=Path, help="read a partial local trace without saving"
    )
    args = p.parse_args()
    if args.save and args.preview:
        p.error("Use a final collected input to save the report.")
    result = run(json.loads((args.preview or SOURCE).read_bytes()))
    if args.save:
        REPORT.write_text(
            json.dumps(result, sort_keys=True, separators=(",", ":")) + "\n",
            encoding="utf8",
        )
    elif not args.preview and json.loads(REPORT.read_bytes()) != result:
        raise SystemExit("Rebuild the checkout surge report")
    print(result["timing"])
    for key, grid in result["mixed"].items():
        print(key, grid["burst"]["groups"]["shuffled"]["exact"])
