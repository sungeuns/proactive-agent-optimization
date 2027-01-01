"""Counterfactual return clocks over Sift publisher snapshots. No device outcomes."""

import json
from hashlib import sha256
from pathlib import Path
from typing import NamedTuple

from . import catch_renew_sift as sift

ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / "research/catch-renew-rejoin-timing-plan.ko.md"
PLAN_SHA = "8135af4ea7839319a7838492a2281ecd7c679c501d2f1999e1155f4541197c95"
OUT = ROOT / "results/catch-renew-rejoin-timing.json"
STOP = 8000
RETURNS = range(0, STOP, 50)
METHODS = ("poll", "future", "rewind", "last", "dated")
BASE = (100, 250, 2000)
GROUPS = ("first", "again", "silent")


class Update(NamedTuple):
    sent: int
    # None means a complete public snapshot with no matching offer.
    end: int | None


class Result(NamedTuple):
    reads: int = 0
    timely: bool = False
    stale: bool = False


def records():
    sift.need(sha256(PLAN.read_bytes()).hexdigest() == PLAN_SHA)
    traces = {}
    for name in GROUPS:
        data = sift.raw(name)
        sift.audit(name, data)
        for row in data["rows"]:
            base = row["base"] * 1000
            active = "removed" not in row["logs"]["json"]
            updates = []
            for cost, page in row["saves"]:
                sent = cost[0]
                sift.need(not page["more"] and 0 <= sent - base < STOP)
                ends = []
                for pid, sku, _, price, fee, stock, sale, start, end in page["items"]:
                    if pid == 10 and sku == "CL-01" and stock and price + fee <= 100000:
                        sift.need(price == sale and start * 1000 <= sent < end * 1000)
                        ends.append(end * 1000 - base)
                updates.append(Update(sent - base, ends[0] if ends else None))
            # Recheck the one-episode assumption before treating a lost candidate
            # between request and response as a cancellation.
            count = sum(u.end is not None for u in updates)
            if name != "silent":
                sift.need(active and count == 1)
            else:
                sift.need(count == int(row["case"] in ("withdraw", "cancel")))
            traces[name + "/" + row["case"]] = (active, updates)
    return traces


def latest(updates, when):
    return next((event for event in reversed(updates) if event.sent <= when), None)


def signal(updates, method, back, delay):
    """Return the first triggering time, before rechecking the current public price."""
    if method == "rewind":
        events = updates
    else:
        events = [event for event in updates if event.sent > back]
        if method in ("last", "dated"):
            prior = latest(updates, back)
            if prior is not None:
                events.insert(0, prior)
        elif method != "future":
            raise ValueError("unknown method")
    for event in events:
        arrived = max(back, event.sent) + delay
        if arrived >= STOP:
            break
        if event.end is not None and (method != "dated" or arrived < event.end):
            return arrived
    return None


def read(updates, sent, delay):
    at_send = latest(updates, sent)
    received = sent + delay
    if at_send is None or at_send.end is None or received + 550 >= at_send.end:
        return Result(1)
    # The agent cannot see changes after sampling the response. The evaluator can.
    if latest(updates, received) != at_send:
        return Result(1, stale=True)
    return Result(1, timely=True)


def evaluate(updates, back, clock=BASE):
    signal_ms, get_ms, period = clock
    now = read(updates, back, get_ms)
    later = back + period
    poll = now
    if not (now.timely or now.stale) and later < STOP:
        second = read(updates, later, get_ms)
        poll = Result(2, second.timely, second.stale)
    out = {"poll": poll}
    for method in METHODS[1:]:
        sent = signal(updates, method, back, signal_ms)
        out[method] = read(updates, sent, get_ms) if sent is not None else Result()
    return now, out


def sweep(traces, clock, detail=False):
    hits = [0] * len(METHODS)
    reads = [0] * len(METHODS)
    cases = {}
    cancel = {"before": [0] * 5, "during": [0] * 5, "reads": [0] * 5}
    split = {"immediate": 0, "future": 0, "both": 0, "neither": 0}
    strict = {}
    for name, (active, updates) in traces.items():
        single = [0] * len(METHODS)
        for back in RETURNS:
            if active:
                direct, decisions = evaluate(updates, back, clock)
            else:
                direct = Result()
                decisions = dict.fromkeys(METHODS, Result())
            if not name.startswith("silent/"):
                future = decisions["future"].timely
                if direct.timely:
                    split["both" if future else "immediate"] += 1
                else:
                    split["future" if future else "neither"] += 1
            for i, method in enumerate(METHODS):
                result = decisions[method]
                if name == "silent/cancel":
                    cancel["before"][i] += result.timely
                    cancel["during"][i] += result.stale
                    cancel["reads"][i] += result.reads
                elif name.startswith("silent/"):
                    sift.need(not result.timely and not result.stale)
                    strict.setdefault(name, [0] * len(METHODS))[i] += result.reads
                else:
                    sift.need(not result.stale)
                    hits[i] += result.timely
                    reads[i] += result.reads
                    single[i] += result.timely
        if detail and not name.startswith("silent/"):
            cases[name] = single
    return {
        "clockMs": list(clock),
        "timely": hits,
        "priceReads": reads,
        "immediateVsFuture": split,
        "cancel": cancel,
        **({"perTrace": cases, "strictControlReads": strict} if detail else {}),
    }


def digest():
    traces = records()
    return {
        "plan": PLAN_SHA,
        "inputs": {name: sift.PINS[name] for name in GROUPS},
        "methods": list(METHODS),
        "returnsMs": [RETURNS.start, RETURNS.stop, RETURNS.step],
        "positivePairs": 12 * len(RETURNS),
        "controlPairs": 5 * len(RETURNS),
        "main": sweep(traces, BASE, True),
        "sensitivity": [
            sweep(traces, c)
            for c in [
                *(
                    (s, d, 2000)
                    for s in (0, 100, 500)
                    for d in (100, 250, 750)
                    if (s, d) != (100, 250)
                ),
                (100, 250, 1000),
                (100, 250, 4000),
            ]
        ],
    }


def main():
    data = digest()
    sift.need(OUT.read_text() == json.dumps(data, indent=2) + "\n")
    print(
        "Sift hypothetical return clocks",
        dict(zip(METHODS, data["main"]["timely"], strict=True)),
        data["positivePairs"],
    )


if __name__ == "__main__":
    main()
