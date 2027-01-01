"""Fixed public maxima for a second look after an acknowledged candidate."""

import json
import sys
from bisect import bisect_right
from collections import Counter
from pathlib import Path

from . import catch_cross as c

FILE = c.ROOT / "results/measured/catch-share-interval.json"
PLAN = c.ROOT / "research/catch-share-interval-plan.ko.md"
PLAN_SHA = "177fa6196778798708d0b53942a2391327a050ab734711969ec6a81aefe8a0a5"
PIN = "d4a5e01ab7861365a73acd8a0d625067f815adb4d37bf736ca36550fda5292a2"
WINDOWS = (15, 60, 180)
WAITS = (14, 15, 16, 17, 30, 59, 60, 61, 62, 90)
MODES = ("changed", "m15", "m60", "m180", "nearest")
METRICS = (
    "first",
    "both",
    "new",
    "need_new",
    "need_old",
    *(k + s for k in MODES for s in ("_fp", "_fn")),
)
require = c.require


def bindings():
    src = Path(__file__).read_bytes()
    pin = f'PIN = "{PIN}"'.encode()
    require(src.count(pin) == 1 and c.sha(PLAN.read_bytes()) == PLAN_SHA)
    return {
        "plan": PLAN_SHA,
        "merchant": c.bindings(),
        "panel": c.PIN,
        "program": c.sha(src.replace(pin, b'PIN = ""')),
    }


def post(rows, t):
    # Prices are effective on the left boundary. Bookkeeping before the
    # first retained change must include the state at that boundary.
    past = [(stamp, value) for stamp, value in rows if stamp <= t]
    require(past and past[0][0] <= t - 180)
    highs = {}
    for width in WINDOWS:
        high = past[-1][1]
        for stamp, p in reversed(past):
            high = max(high, p)
            if stamp <= t - width:
                break
        highs[width] = high
    return past[-1][1], highs


def decide(packet, cap, lag):
    """Inputs describe the second quote after a confirmed first candidate."""
    require(type(lag) is int and 1 <= lag <= 180)
    current, high = packet
    require(set(high) == set(WINDOWS) and current <= high[15] <= high[60] <= high[180])
    if current > cap:
        return "quiet"
    if any(w <= lag and high[w] > cap for w in WINDOWS):
        return "review"
    if any(w >= lag - 1 and high[w] <= cap for w in WINDOWS):
        return "quiet"
    return "history"


def score(path, t, lag, first, second, limit):
    # Compare with the last entry in the full time-ordered public record.
    prev, _ = c.target(path, limit, t)
    entry, v = c.target(path, limit, t + lag)
    require(prev is not None and prev > t - 180 and first[0] <= limit < first[1][180])
    current, high = second
    active = current <= limit < high[180]
    require(v == current and active == (entry is not None and entry > t + lag - 180))
    fresh = entry is not None and entry > t
    action = decide(second, limit, lag)
    require(action == "history" or (action == "review") == fresh)
    nearest = min((15, 60), key=lambda w: abs(lag - w))
    votes = {
        "changed": active and (current, high[180]) != (first[0], first[1][180]),
        "nearest": active and high[nearest] > limit,
    }
    for w in WINDOWS:
        votes["m" + str(w)] = active and high[w] > limit
        if lag in (w, w + 1):
            require(votes["m" + str(w)] == fresh)
    flags = {"first"}
    if active:
        flags.add("both")
    if fresh:
        flags.add("new")
    if action == "history":
        flags.add("need_new" if fresh else "need_old")
    for k, yes in votes.items():
        if yes != fresh:
            flags.add(k + ("_fp" if yes else "_fn"))
    return flags


def caps(rows, t, first):
    low, high = first[0], first[1][180]
    # The truth and all tested comparisons are constant up to the next
    # distinct price. At first eligibility the maximum is strictly excluded.
    return sorted({p for stamp, p in rows if stamp <= t and low <= p < high})


def extend(path, rows, times, t, lag):
    if lag <= 60:
        return path
    start = bisect_right(times, t + 60)
    end = bisect_right(times, t + lag)
    extra = rows[start:end]
    if any(v is None for _, v in extra):
        return None
    return path + extra


def empty():
    return Counter({k: 0 for k in METRICS})


def simulate():
    by_lag = {}
    for lag in WAITS:
        counts = empty()
        for age in range(180):
            x = [(0, 110), (180 - age, 90)]
            counts.update(score(x, 180, lag, post(x, 180), post(x, 180 + lag), 100))
        for offset in range(1, lag):
            x = [(0, 110), (180, 90), (180 + offset, 110), (181 + offset, 90)]
            counts.update(score(x, 180, lag, post(x, 180), post(x, 180 + lag), 100))
        by_lag[str(lag)] = dict(counts)
    return by_lag


def replay():
    _, source = c.group()
    ref = c.read()["fuels"]["Unleaded"]
    groups = {str(d): {k: empty() for k in ("20", "0", "any")} for d in WAITS}
    breaks = Counter({str(d): 0 for d in WAITS})
    total = 0
    for raw in source["Unleaded"].values():
        rows = c.timeline(raw, Counter())
        times = [s for s, _ in rows]
        for t in c.GRID:
            history = c.enroll(rows, times, t)
            if isinstance(history, str):
                continue
            total += 1
            if len(history) == 1:
                continue
            first = post(history, t)
            if first[0] == first[1][180]:
                continue
            for lag in WAITS:
                path = extend(history, rows, times, t, lag)
                if path is None:
                    breaks[str(lag)] += 1
                    continue
                second = post(path, t + lag)
                panel = groups[str(lag)]
                for k in ("20", "0"):
                    cap = history[0][1] - int(k)
                    if first[0] <= cap < first[1][180]:
                        panel[k].update(score(path, t, lag, first, second, cap))
                flags = set()
                for cap in caps(path, t + lag, first):
                    flags.update(score(path, t, lag, first, second, cap))
                panel["any"].update(flags)
    require(total == ref["stats"]["included"])
    return {
        "sources": bindings(),
        "included": total,
        "groups": groups,
        "extra_gaps_among_first": dict(breaks),
        "simulations": simulate(),
    }


def audit(payload):
    require(c.encode(payload["sources"]) == c.encode(bindings()))
    require(c.encode(payload["simulations"]) == c.encode(simulate()))
    ref = c.read()["fuels"]["Unleaded"]
    require(payload["included"] == ref["stats"]["included"])
    require(
        set(payload["groups"])
        == set(payload["extra_gaps_among_first"])
        == set(map(str, WAITS))
    )
    all_first = payload["groups"]["15"]["any"]["first"]
    for lag in WAITS:
        key = str(lag)
        groups = payload["groups"][key]
        gaps = payload["extra_gaps_among_first"][key]
        require(
            set(groups) == {"20", "0", "any"}
            and groups["any"]["first"] + gaps == all_first
        )
        if lag <= 60:
            require(gaps == 0)
            for k in ("20", "0"):
                require(groups[k]["first"] == ref["grid"][k]["0"]["eligible"])
        for code, metrics in groups.items():
            require(set(metrics) == set(METRICS))
            require(
                all(
                    type(v) is int and 0 <= v <= metrics["first"]
                    for v in metrics.values()
                )
            )
            require(
                metrics["new"]
                <= metrics["both"]
                <= metrics["first"]
                <= payload["included"]
            )
            require(metrics["need_new"] <= metrics["new"])
            for mode in MODES:
                require(metrics[mode + "_fn"] <= metrics["new"])
                require(metrics[mode + "_fp"] <= metrics["both"])
                if code != "any":
                    require(metrics[mode + "_fp"] <= metrics["both"] - metrics["new"])
            if lag in (15, 16, 60, 61):
                require(
                    not any(
                        metrics[m]
                        for m in ("need_old", "need_new", "nearest_fp", "nearest_fn")
                    )
                )
    return payload


def read():
    raw = FILE.read_bytes()
    require(c.sha(raw) == PIN)
    data = json.loads(raw)
    require(c.encode(data) == raw)
    return audit(data)


if __name__ == "__main__":
    require(sys.argv[1:] in ([], ["--replay"]))
    data = read()
    if sys.argv[1:]:
        require(c.encode(replay()) == c.encode(data))
    for lag in WAITS:
        x = data["groups"][str(lag)]["20"]
        print(
            lag,
            x["first"],
            x["new"],
            x["nearest_fp"],
            x["nearest_fn"],
            x["need_new"],
            x["need_old"],
        )
