"""Retrospective closure check, with locked dates from the initial timing study."""

import argparse
import json
from datetime import date

from . import catch_renew_clockfit as c

check, encode, sha = c.check, c.encode, c.sha
OUT = c.OUT.with_name("catch-renew-clockfit-close.json")
PLAN = c.PLAN.with_name("catch-renew-clockfit-close-plan.ko.md")
PIN = "6efc6684913901cc0969e295e5a139ac8079b61d5bc98b42d7eb4789b73cc4ef"
RESULT = "267195d9842db3f5f5b266022f2f459c3343b532318997781676bba89a9efb5f"
METHODS = ("common", "weekday", "minus", "plus")
STATES = ("closed", "gap", "end", "open")
LIMITS = (0, 1, 2)


def empty():
    return {
        "opportunities": 0,
        "methods": {
            m: {str(t): {"hit": 0, "gain": 0, "loss": 0} for t in LIMITS}
            for m in METHODS
        },
    }


def observe(values, slots):
    """Independent reverse lookup for the first target, including its own witness."""
    check(8 <= len(values) <= 15 and values[0] > 0 and all(values[:8]))

    def proof(t):
        prior = next((i for i in range(t - 1, 0, -1) if values[i] < 0), 0)
        if 0 < values[t] <= values[0] and prior and values[t] < -values[prior]:
            return prior
        return 0

    first = next((t for t in range(1, 8) if proof(t)), 0)
    if not first:
        return None
    # Only the original seven panel window enters the appointment score.
    delayed = {}
    for method in METHODS:
        wake = slots[method]
        delayed[method] = wake - first if proof(wake) == proof(first) else None
    for v in values[first + 1 :]:
        if v <= 0:
            return ("closed" if v < 0 else "gap"), delayed
    return ("open" if len(values) == 15 else "end"), delayed


def add(row, delays):
    row["opportunities"] += 1
    for t in LIMITS:
        matched = {m for m, d in delays.items() if d is not None and 0 <= d <= t}
        for m in METHODS:
            item = row["methods"][m][str(t)]
            item["hit"] += m in matched
            item["gain"] += m in matched and "common" not in matched
            item["loss"] += m not in matched and "common" in matched


def summarize(panels, weekdays, calendar):
    output = {
        cohort: {k: empty() for k in ("total", *STATES)}
        for cohort in ("all", "full_calendar")
    }
    for i in range(len(panels) - 7):
        visits = {m: calendar[m][weekdays[i]][0] for m in METHODS}
        for key, value in panels[i].items():
            if value <= 0:
                continue
            prices = tuple(row.get(key, 0) for row in panels[i : i + 15])
            if not all(prices[:8]):
                continue
            observation = observe(prices, visits)
            if observation is not None:
                state, delays = observation
                for cohort, runs in output.items():
                    if cohort == "all" or len(prices) == 15:
                        for tag in ("total", state):
                            add(runs[tag], delays)
    return output


def replay():
    primary = c.verify()
    manifest, _ = c.ext.read()
    entries = [c.ext.plate(day, 0) for day in c.ext.LATER]
    check(
        encode([r for _, _, r in entries]) == encode(manifest["files"][-len(entries) :])
    )
    panels = [a for a, _, _ in entries]
    weekdays = [date.fromisoformat(day).weekday() for day in c.ext.LATER]
    observed = summarize(panels, weekdays, primary["groups"]["discount"]["slots"]["1"])
    return validate(
        {"primary": c.RESULT, "plan": sha(PLAN.read_bytes()), "groups": observed}
    )


def validate(doc):
    main = c.verify()["groups"]["discount"]["test"]
    check(doc["primary"] == c.RESULT and doc["plan"] == PIN == sha(PLAN.read_bytes()))
    groups = doc["groups"]
    check(set(groups) == {"all", "full_calendar"})
    check(groups["all"]["total"]["opportunities"] == main["eligible"])
    check(groups["full_calendar"]["end"]["opportunities"] == 0)
    for m in METHODS:
        p = main["budgets"]["1"]["methods"][m]["seller"]
        one = groups["all"]["total"]["methods"][m]["1"]
        check(
            (p["timely"], p["timely_gain"], p["timely_loss"])
            == (one["hit"], one["gain"], one["loss"])
        )
    for group in groups.values():
        check(set(group) == {"total", *STATES})
        check(
            sum(group[t]["opportunities"] for t in STATES)
            == group["total"]["opportunities"]
        )
        for key, item in group.items():
            size = item["opportunities"]
            check(
                type(size) is int and 0 <= size <= groups["all"][key]["opportunities"]
            )
            check(set(item["methods"]) == set(METHODS))
            for method, results in item["methods"].items():
                previous = 0
                check(set(results) == {"0", "1", "2"})
                for t in ("0", "1", "2"):
                    row = results[t]
                    check(set(row) == {"hit", "gain", "loss"})
                    check(all(type(v) is int and 0 <= v <= size for v in row.values()))
                    check(previous <= row["hit"] <= size and row["gain"] <= row["hit"])
                    check(
                        row["hit"] - row["gain"] + row["loss"]
                        == item["methods"]["common"][t]["hit"]
                    )
                    previous = row["hit"]
                    if key == "total":
                        for field, value in row.items():
                            check(
                                value
                                == sum(
                                    group[s]["methods"][method][t][field]
                                    for s in STATES
                                )
                            )
    return doc


def verify():
    raw = OUT.read_bytes()
    check(sha(raw) == RESULT)
    doc = json.loads(raw)
    check(encode(doc) == raw)
    return validate(doc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    saved = verify()
    if args.replay:
        check(encode(replay()) == encode(saved))
    for scope, series in saved["groups"].items():
        for key, item in series.items():
            print(
                scope,
                key,
                item["opportunities"],
                {m: t["1"]["hit"] for m, t in item["methods"].items()},
            )
