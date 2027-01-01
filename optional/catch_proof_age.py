"""Check review decisions at a fixed return time, independent of the clock study."""

import json
import sys
from bisect import bisect_right
from itertools import product
from pathlib import Path

from . import catch_detour_history as h
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

PLAN = ROOT / "research/catch-proof-age-plan.ko.md"
FILE = ROOT / "results/measured/catch-proof-age.json"
PLAN_SHA = "e8920ae46723eb3623e189c4cb9f19d4aacce94c30bdc8f69f911b8a475972fb"
PIN = "9315995f3e14d1832747f8cf5b60bee56e78d8d6832e9f7a9ced56b39431bbf4"
LIMIT = 3 * h.HOUR
SIZES = (2, 7, 13, 25)
ARMS = ("file", "changed", "previous", "delta", "conservative")
CAPS = {"equal": 0, "below": 20}
FIELDS = (
    "tp",
    "fp",
    "tn",
    "fn",
    "fp_old",
    "fp_absent",
    "fn_missing",
    "fn_old",
    "fn_guard",
)


def sources():
    raw = Path(__file__).read_bytes()
    line = f'PIN = "{PIN}"'.encode()
    need(raw.count(line) == 1 and digest(PLAN.read_bytes()) == PLAN_SHA)
    return {
        "plan": PLAN_SHA,
        "analysis": digest(raw.replace(line, b'PIN = ""')),
        "panel": h.sources(),
    }


def blank():
    return {
        "requests": 0,
        "rows": dict.fromkeys(ARMS, 0),
        "caps": {c: {a: dict.fromkeys(FIELDS, 0) for a in ARMS} for c in CAPS},
    }


def truth(rows, cap):
    """Independent forward definition. An active state on signup is not a crossing."""
    entered = None
    outside = False
    for when, price in rows:
        if price > cap:
            outside = True
            entered = None
        elif outside:
            entered = when
            outside = False
    return entered


def predict(rows, cap):
    """Find the last observed excess, returning its time and next observed state."""
    following = None
    for when, price in reversed(rows):
        if price > cap:
            return when, following
        following = when
    return None, None


def views(rows, visits):
    snapshots, clock, pairs, edits = [], {}, {}, []
    cost = 0
    synced = -1
    for when, pos in visits:
        stamp, price = rows[pos]
        snapshots.append((when, price))
        clock[stamp] = price
        if pos:
            t, v = rows[pos - 1]
            pairs[t] = v
            cost += 1
        pairs[stamp] = price
        edits.extend(rows[synced + 1 : pos + 1])
        synced = pos
    n = len(visits)
    need(edits == rows)
    return (snapshots, sorted(clock.items()), sorted(pairs.items()), edits), (
        n,
        n,
        n + cost,
        len(edits),
        n,
    )


def score(counts, actual, prediction, cutoff, guard=False):
    over, entry = prediction
    rejected = guard and entry is not None and over <= cutoff
    yes = entry is not None and entry > cutoff and not rejected
    if actual is not None and actual > cutoff:
        if yes:
            counts["tp"] += 1
        else:
            counts["fn"] += 1
            counts[
                "fn_missing"
                if entry is None
                else "fn_old"
                if entry <= cutoff
                else "fn_guard"
            ] += 1
    elif yes:
        counts["fp"] += 1
        counts["fp_absent" if actual is None else "fp_old"] += 1
    else:
        counts["tn"] += 1


def run(out, rows, visits):
    data, costs = views(rows, visits)
    cutoff = visits[-1][0] - LIMIT
    out["requests"] += len(visits)
    for arm, cost in zip(ARMS, costs, strict=True):
        out["rows"][arm] += cost
    for key, offset in CAPS.items():
        cap = rows[0][1] - offset
        need(cap > 0)
        actual = truth(rows, cap)
        predictions = [predict(seq, cap) for seq in data]
        need(predictions[-1][1] == actual)
        predictions.append(predictions[0])
        for arm, result in zip(ARMS, predictions, strict=True):
            score(out["caps"][key][arm], actual, result, cutoff, arm == "conservative")


def synthetic():
    count = 0
    for prices in product((100, 120, 140), repeat=5):
        rows = [
            (i * h.HOUR, v) for i, v in enumerate(prices) if not i or prices[i - 1] != v
        ]
        times = [t for t, _ in rows]
        for stride in (1, 2, 4):
            visits = [
                (t, bisect_right(times, t) - 1)
                for t in range(0, 4 * h.HOUR + 1, stride * h.HOUR)
            ]
            case = blank()
            run(case, rows, visits)
            for key, offset in CAPS.items():
                cap = prices[0] - offset
                expected = prices[-1] <= cap and any(v > cap for v in prices[1:4])
                arms = case["caps"][key]
                need(arms["delta"]["tp"] == int(expected))
                need(arms["conservative"]["fp"] == 0)
                if stride == 1:
                    need(arms["file"]["tp"] == int(expected))
            count += 1
    return count


def measure():
    _, panels = h.panels()
    result = {}
    for hours in (72, 144):
        budgets = {str(n): blank() for n in SIZES}
        eligible = held = 0
        for month in h.STARTS[1:]:
            start = h.start_time(month)
            for raw in panels[month]:
                times = [t for t, _ in raw]
                for (left, i), _, (right, j) in h.timeline(times, start, hours):
                    rows = list(raw[i : j + 1])
                    if any(not v for _, v in rows):
                        held += 1
                        continue
                    eligible += 1
                    for n in SIZES:
                        step = (right - left) // (n - 1)
                        visits = [
                            (t, bisect_right(times, t) - 1 - i)
                            for t in range(left, right + 1, step)
                        ]
                        need(
                            len(visits) == n
                            and visits[-1] == (right, j - i)
                            and step >= LIMIT
                        )
                        run(budgets[str(n)], rows, visits)
        result[str(hours)] = {"eligible": eligible, "held": held, "budgets": budgets}
    return {"sources": sources(), "hours": result, "checks": synthetic()}


def check(doc):
    exact(doc["sources"], sources())
    need(doc["checks"] == synthetic() == 729)
    exact(sorted(doc["hours"]), ["144", "72"])
    for hours, panel in doc["hours"].items():
        count = panel["eligible"]
        need(
            (count, panel["held"]) == ((68206, 606) if hours == "72" else (68043, 769))
        )
        base = panel["budgets"]["2"]
        exact(sorted(panel["budgets"]), sorted(map(str, SIZES)))
        for n, budget in panel["budgets"].items():
            h.shape(budget, blank())
            total = count * int(n)
            need(budget["requests"] == total)
            costs = budget["rows"]
            need(costs["file"] == costs["changed"] == costs["conservative"] == total)
            need(total <= costs["previous"] <= 2 * total - count)
            need(costs["delta"] == base["rows"]["delta"])
            for key, arms in budget["caps"].items():
                valid = base["caps"][key]["delta"]["tp"]
                for name, r in arms.items():
                    need(
                        r["tp"] + r["fn"] == valid
                        and r["tn"] + r["fp"] == count - valid
                    )
                    need(r["fp"] == r["fp_old"] + r["fp_absent"])
                    need(r["fn"] == r["fn_missing"] + r["fn_old"] + r["fn_guard"])
                    need(r["fp_absent"] == 0)
                    if name == "delta":
                        need(r["fn"] == r["fp"] == 0)
                    if name == "conservative":
                        need(r["tp"] == r["fp"] == 0)
                    else:
                        need(r["fn_guard"] == 0)
    return doc


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw)
    need(raw == canonical(doc) and digest(raw) == PIN)
    return check(doc)


if __name__ == "__main__":
    if sys.argv[1:] == ["--measure"]:
        doc = check(measure())
        with FILE.open("xb") as out:
            out.write(canonical(doc))
    else:
        need(sys.argv[1:] in ([], ["--replay"]))
        doc = read()
        if sys.argv[1:]:
            exact(measure(), doc)
    print(doc["checks"], digest(canonical(doc)))
