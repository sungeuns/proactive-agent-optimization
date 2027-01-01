"""Offline counterfactuals on one frozen checkout path, not live delivery."""

import hashlib
import json
from collections import Counter
from pathlib import Path

from . import catch_renew_nowfeed as trial

OUT = Path(__file__).resolve().parents[1] / "results/catch-renew-nowfeed-sweep.json"
BASE = 280000
DEPTHS = (1, 2, 3, 4, 8, 32)
PERIODS = (*range(1, 13), 24, 42, 84)
POLICIES = (
    "instant",
    "poll",
    "current",
    "every",
    "unchecked",
    "hybrid",
    *(k + str(d) for k in ("peak", "raw") for d in DEPTHS),
)
PIN = "188b71a730780dc6ad5448003b9046ea3f6d1a57ddc77cce7b8817693a4e5318"


def need(ok):
    if not ok:
        raise ValueError("Invalid NowFeed replay")


def amounts(rows):
    need(len(rows) == 86)
    values = []
    published = []
    for t, row in enumerate(rows):
        q = json.loads(row["source"])
        a, b = q["quote"]["lines"]
        amount = a[2] + b[2]
        need(
            row["t"] == t
            and a[:2] == ["A", 2]
            and b == ["B", 1, 97000]
            and amount == q["quote"]["basket_minor"]
        )
        if not values or values[-1] != amount:
            p = row["published"]
            need(
                p["amount"] == amount
                and p["at"] == q["at"]
                and p["rev"] == len(published) + 1
            )
            prior = []
            maximum = amount
            for i, x in reversed(published):
                if x > maximum:
                    prior.append([i, x])
                    maximum = x
            need(p["peaks"] == prior[:32])
            published.append((p["rev"], amount))
        else:
            need(row["published"] is None)
        values.append(amount)
    need(values[0] == values[-1] == max(values) == 289000)
    return values


def seller(values, skip=0):
    """Update bounded memories online, independently for each depth."""
    last = []
    kept = {d: [] for d in DEPTHS}
    frames = []
    for t, amount in enumerate(values):
        if (not t or not skip or (t - 1) % 4 + 1 != skip) and (
            not last or amount != last[-1][1]
        ):
            for d in DEPTHS:
                newer = kept[d] + last[-1:]
                kept[d] = [(r, a) for r, a in newer if a > amount][-d:]
            last.append((t, amount))
            last = last[-max(DEPTHS) - 1 :]
        frames.append(
            (
                last[-1],
                {
                    **{"peak" + str(d): kept[d] for d in DEPTHS},
                    **{"raw" + str(d): last[-d - 1 : -1] for d in DEPTHS},
                },
            )
        )
    return frames


def truth(values, cap):
    key = None
    truth = [None]
    for t in range(1, len(values)):
        if values[t - 1] > cap >= values[t]:
            key = t
        if values[t] > cap:
            key = None
        truth.append(key)
    return truth


def run(values, events, frames, cap, ticks):
    ticks = tuple(ticks)
    alarms = {k: [] for k in POLICIES}
    previous = unchecked = (0, values[0])
    last_seen = values[0]
    last_public = 0
    for t in ticks:
        (r, amount), memory = frames[t]
        if values[t] <= cap < last_seen:
            alarms["current"].append((t, values[t]))
        # Sensitivity analysis after the omission trial. Accept a fresh local
        # quote even when a new public confirmation is missing. Consume public
        # evidence only once, including a high head which is itself outdated.
        if values[t] <= cap and (
            last_seen > cap
            or any(
                i > last_public and v > cap for i, v in [*memory["peak32"], (r, amount)]
            )
        ):
            alarms["hybrid"].append((t, values[t]))
        last_public = r
        last_seen = values[t]
        for arm, old in memory.items():
            if (
                r > previous[0]
                and amount == values[t]
                and amount <= cap
                and (
                    previous[1] > cap
                    or any(i > previous[0] and v > cap for i, v in old)
                )
            ):
                alarms[arm].append((t, amount))
        if r > previous[0] and amount == values[t]:
            if amount <= cap:
                alarms["every"].append((t, amount))
            previous = (r, amount)
        if r > unchecked[0]:
            if amount <= cap and (
                unchecked[1] > cap
                or any(i > unchecked[0] and v > cap for i, v in memory["peak32"])
            ):
                alarms["unchecked"].append((t, amount))
            unchecked = (r, amount)
    # The evaluator alone sees the full time series. The two oracles are bounds.
    alarms["instant"] = [(t, values[t]) for t, e in enumerate(events) if e == t]
    visited = set()
    for t in ticks:
        e = events[t]
        if e is not None and e not in visited:
            alarms["poll"].append((t, values[t]))
            visited.add(e)
    result = {}
    for k, calls in alarms.items():
        hit = set()
        duplicate = wrong = 0
        for t, v in calls:
            target = events[t]
            if target is None or values[t] != v:
                wrong += 1
            elif target in hit:
                duplicate += 1
            else:
                hit.add(target)
        result[k] = (len(hit), len(alarms["instant"]) - len(hit), duplicate, wrong)
    return result


def sweep(values):
    budgets = sorted({BASE} | {a + d for a in values for d in (-1, 0, 1)})
    trace = {c: truth(values, c) for c in budgets}
    groups = {}
    example = None
    for skip in range(5):
        frames = seller(values, skip)
        for period in PERIODS:
            for c in [BASE] if skip else budgets:
                for first in range(1, period + 1):
                    ticks = range(first, len(values) - 1, period)
                    row = run(values, trace[c], frames, c, ticks)
                    need(
                        row["hybrid"][0] >= row["current"][0]
                        and row["hybrid"][2:] == (0, 0)
                    )
                    if not skip:
                        need(row["peak32"] == row["poll"])
                    if (skip, period, c, first) == (0, 3, BASE, 3):
                        example = row
                    labels = (
                        ["skip"]
                        if skip
                        else (["all", "base"] if c == BASE else ["all"])
                    )
                    for label in labels:
                        aggregate = groups.setdefault(label, {}).setdefault(
                            str(period), Counter()
                        )
                        aggregate["runs"] += 1
                        aggregate["reads"] += len(ticks)
                        for k, (h, m, d, w) in row.items():
                            if h or m or d or w:
                                aggregate[k + "-hit"] += h
                                aggregate[k + "-miss"] += m
                                aggregate[k + "-dup"] += d
                                aggregate[k + "-wrong"] += w
                        gain = row["peak32"][0] - row["current"][0]
                        aggregate[
                            "gain" if gain > 0 else "loss" if gain < 0 else "tie"
                        ] += 1
    report = {}
    for label, periods in groups.items():
        report[label] = {
            p: {
                "runs": z["runs"],
                "reads": z["reads"],
                "gain_tie_loss": [z[k] for k in ("gain", "tie", "loss")],
                "arms": {
                    k: [
                        z[k + "-" + column]
                        for column in ("hit", "miss", "dup", "wrong")
                    ]
                    for k in POLICIES
                },
            }
            for p, z in periods.items()
        }
    return {
        "source": trial.PIN,
        "budgets": budgets,
        "groups": report,
        "reference": {k: list(v) for k, v in example.items()},
    }


def main():
    data = sweep(amounts(trial.frozen()["trial"]))
    raw = OUT.read_bytes()
    need(hashlib.sha256(raw).hexdigest() == PIN and json.loads(raw) == data)
    print(json.dumps(data["reference"], sort_keys=True))


if __name__ == "__main__":
    main()
