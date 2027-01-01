"""Freeze and replay checkout schedules for one unannounced opportunity per watch."""

import argparse
import json
from itertools import combinations
from pathlib import Path

LIMIT = 1 << 20
SETTINGS = {"horizon", "latency", "reserve", "budget", "train"}
FIXED = "fixed"
RELATIVE = "after_signal"


def require(condition):
    if not condition:
        raise ValueError("Invalid surprise comparison")


def integer(value, lower, upper):
    require(type(value) is int and lower <= value <= upper)


def validate(rows, horizon, maximum):
    require(type(rows) is list and 1 <= len(rows) <= maximum)
    for row in rows:
        require(type(row) is dict and set(row) == {"start", "end", "signal"})
        start, end, signal = row["start"], row["end"], row["signal"]
        if start is None:
            require(end is None)
        else:
            integer(start, 0, horizon - 1)
            integer(end, start + 1, horizon)
        if signal is not None:
            integer(signal, 0, horizon - 1)


def candidates(rows, margin, kind):
    """Each useful check can move left to one of the intervals' starting points."""
    intervals = []
    for i, row in enumerate(rows):
        base = 0 if kind == FIXED else row["signal"]
        if row["start"] is None or base is None:
            continue
        left = max(0, row["start"] - base)
        right = row["end"] - margin - base
        if left < right:
            intervals.append((left, right, 1 << i))
    for t in sorted({left for left, _, _ in intervals}):
        mask = sum(bit for left, right, bit in intervals if left <= t < right)
        yield (kind, t), mask


def best(points, budget):
    """Exact maximum over all unions of <= budget columns. Prefer fewer slots."""
    unique = {}
    for point, mask in points:
        unique.setdefault(mask, point)
    score, winner = 0, ()
    for size in range(1, min(budget, len(unique)) + 1):
        for choice in combinations(unique, size):
            union = 0
            for mask in choice:
                union |= mask
            hits = union.bit_count()
            if hits > score:
                score, winner = hits, choice
    return [unique[mask] for mask in winner]


def policy(points):
    return {
        kind: [t for source, t in points if source == kind]
        for kind in (FIXED, RELATIVE)
    }


def attempts(config, plan, signal):
    """Only the horizon and an already received signal determine when to request."""
    stop = config["horizon"] - config["latency"] - config["reserve"]
    times = set(plan[FIXED])
    if signal is not None:
        times.update(signal + t for t in plan[RELATIVE] if signal + t < stop)
    # In the opportunistic plan, a signal can displace the last regular check.
    # Future arrivals never change a decision before arrival.
    return sorted(times)[: config["budget"]]


def replay(config, rows, plan):
    latency = config["latency"]
    margin = latency + config["reserve"]
    hits = checks = 0
    for i, row in enumerate(rows):
        answered = None
        for t in attempts(config, plan, row["signal"]):
            if answered is not None and t >= answered:
                break
            checks += 1
            if (
                answered is None
                and row["start"] is not None
                and row["start"] <= t
                and t + margin < row["end"]
            ):
                hits |= 1 << i
                answered = t + latency
    return hits, checks


def evaluate(config, rows, plans):
    margin = config["latency"] + config["reserve"]
    live = [r for r in rows if r["start"] is not None]
    scores = {key: replay(config, rows, p) for key, p in plans.items()}
    fixed = scores[FIXED][0]
    return {
        "watches": len(rows),
        "eligible": len(live),
        "too_short": sum(r["end"] - r["start"] <= margin for r in live),
        "no_signal_eligible": sum(r["signal"] is None for r in live),
        "signals": sum(r["signal"] is not None for r in rows),
        "results": {
            key: {
                "hits": hits.bit_count(),
                "missed": len(live) - hits.bit_count(),
                "checks": checks,
                "gain_vs_fixed": (hits & ~fixed).bit_count(),
                "loss_vs_fixed": (fixed & ~hits).bit_count(),
            }
            for key, (hits, checks) in scores.items()
        },
    }


def fit(data):
    """Freeze a comparison before opening the subsequent test cohort."""
    require(type(data) is dict and set(data) in (SETTINGS, SETTINGS | {"test"}))
    config = {k: data[k] for k in ("horizon", "latency", "reserve", "budget")}
    horizon, budget = config["horizon"], config["budget"]
    integer(horizon, 1, 604800000)
    integer(config["latency"], 0, horizon - 1)
    integer(config["reserve"], 0, horizon - 1)
    margin = config["latency"] + config["reserve"]
    usable = horizon - margin
    integer(budget, 1, min(3, usable))
    train = data["train"]
    validate(train, horizon, 128)
    absolute = list(candidates(train, margin, FIXED))
    relative = list(candidates(train, margin, RELATIVE))
    immediate = next((mask for (_, t), mask in relative if t == 0), 0)
    retries = best([(point, mask & ~immediate) for point, mask in relative], budget - 1)
    fixed = best(absolute, budget)
    periodic = [(FIXED, (2 * i + 1) * usable // (2 * budget)) for i in range(budget)]
    plans = {
        "periodic": policy(periodic),
        FIXED: policy(fixed),
        "immediate": policy([(RELATIVE, 0)]),
        "relative": policy(best(relative, budget)),
        "joint": policy(best(absolute + relative, budget)),
        "opportunistic": policy(fixed + [(RELATIVE, 0)]),
        "retry": policy([(RELATIVE, 0)] + retries),
    }
    train_stats = evaluate(config, train, plans)
    scores = train_stats["results"]
    selected = min(plans, key=lambda k: (-scores[k]["hits"], scores[k]["checks"]))
    return {
        "config": config,
        "plans": plans,
        "selected_on_train": selected if scores[selected]["hits"] else None,
        "train": train_stats,
    }


def compare(data):
    frozen = fit(data)
    require("test" in data)
    validate(data["test"], data["horizon"], 8192)
    return frozen | {"test": evaluate(frozen["config"], data["test"], frozen["plans"])}


def unique(pairs):
    obj = dict(pairs)
    require(len(pairs) == len(obj))
    return obj


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("input", type=Path)
    parser.add_argument("--fit", action="store_true", help="use only train")
    args = parser.parse_args()
    try:
        with args.input.open("rb") as stream:
            buf = stream.read(LIMIT + 1)
        require(len(buf) <= LIMIT)
        data = json.loads(buf.decode("utf8"), object_pairs_hook=unique)
        print(json.dumps(fit(data) if args.fit else compare(data), indent=2))
    except (ValueError, RecursionError, OSError):
        parser.error("Supply anonymous input like examples/surprise/plan.json")


if __name__ == "__main__":
    main()
