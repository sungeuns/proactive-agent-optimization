"""Counterfactual delays on public price histories. No messages or orders."""

import json
import sys
from bisect import bisect_right
from collections import Counter
from datetime import timedelta
from pathlib import Path

from . import catch_clock_days as days
from . import catch_cross as c
from .catch_share_days import CUTS, selection

require = c.require
PLAN = c.ROOT / "research/catch-clock-wire-delay-plan.ko.md"
PLAN_SHA = "30a4c41d81b16b9e6c58469242ed8939995324266a8e47ed0e0b903cd171445c"
WIRE = c.ROOT / "results/measured/catch-clock-wire.json"
WIRE_SHA = "35e628cbf66bc544e3150f46004c4ab216a1449b6046c168a4a5c24c584ae2e8"
FILE = c.ROOT / "results/measured/catch-clock-wire-delay.json"
PIN = "dc8648d32c8218ccd0e6050b07a25c7593b273bb0978376bc531b3fc57246fb9"
KEYS = (
    "expired",
    "unknown",
    "ended",
    "changed",
    "same",
    "last_held",
    "last_early",
    "last_saved",
    "last_invalid",
    "last_unknown",
    "entry_early",
    "entry_saved",
    "entry_invalid",
    "entry_unknown",
)
EARLY = 5
COLUMNS = len(KEYS)


def bindings():
    src = Path(__file__).read_bytes()
    pin = f'PIN = "{PIN}"'.encode()
    require(src.count(pin) == 1 and c.sha(PLAN.read_bytes()) == PLAN_SHA)
    require(c.sha(WIRE.read_bytes()) == WIRE_SHA)
    return {
        "plan": PLAN_SHA,
        "clock": WIRE_SHA,
        "source": c.bindings(),
        "reader": c.sha(Path(days.__file__).read_bytes()),
        "program": c.sha(src.replace(pin, b'PIN = ""')),
    }


def schedule(now, at, lag, allow):
    """-1 is a hold. The user may allow moving a review to the earlier slot."""
    require(type(now) is int and type(at) is int and now - c.SPAN < at <= now)
    require(type(lag) is int and lag in days.LAGS and type(allow) is bool)
    if now + lag < at + c.SPAN:
        return lag
    if allow and EARLY < lag and now + EARLY < at + c.SPAN:
        return EARLY
    return -1


def classify(path, limit, now, entry, price, gap, lag):
    then = now + lag
    if then >= entry + c.SPAN:
        return "expired"
    if then >= gap:
        return "unknown"
    new, total = c.target(path, limit, then)
    if new != entry:
        return "ended"
    return "same" if total == price else "changed"


def values(path, limit, now, entry, price, gap, last):
    require(entry <= last <= now)
    at_five = classify(path, limit, now, entry, price, gap, EARLY)
    result = []
    for lag in days.LAGS:
        reason = classify(path, limit, now, entry, price, gap, lag)
        line = [int(reason == k) for k in KEYS[:5]]
        held = schedule(now, last, lag, False) < 0
        require(not held or reason == "expired")
        line.append(int(held))
        for stamp in (last, entry):
            moved = lag > EARLY and schedule(now, stamp, lag, True) == EARLY
            require(not moved or reason == "expired")
            line.extend(
                (
                    int(moved),
                    int(moved and at_five == "same"),
                    int(moved and at_five not in ("unknown", "same")),
                    int(moved and at_five == "unknown"),
                )
            )
        result.append(line)
    return result


def zero():
    return [[0] * COLUMNS for _ in days.LAGS]


def add(out, sample):
    for dst, src in zip(out, sample, strict=True):
        for i, v in enumerate(src):
            dst[i] += v


def events(path, t, gap):
    # A crossing requires an actual drop in the recoverable window.
    if not any(
        t - c.SPAN < at <= t + max(days.VISITS) and v < path[i - 1][1]
        for i, (at, v) in enumerate(path)
        if i
    ):
        return
    prior = path[0][0]
    for delay in days.VISITS:
        now = t + delay
        data = c.pack(path, now)
        price, bands = data["bands"]
        last = data["clock"][0][0]
        for cut in CUTS:
            cap = path[0][1] - cut
            when = (
                next((stamp for stamp, value in bands if cap < value), None)
                if price <= cap
                else None
            )
            actual, total = c.target(path, cap, now)
            require(price == total)
            require(
                when
                == (actual if actual is not None and actual > now - c.SPAN else None)
            )
            if when is not None and when > prior:
                yield delay, cut, values(path, cap, now, when, price, gap, last)
        prior = now


def empty():
    return {
        "all": zero(),
        "sample": zero(),
        "other": zero(),
        **{f"cut{k}": zero() for k in CUTS},
        **{f"hour{k}": zero() for k in range(0, 24, 6)},
        **{f"month{k}": zero() for k in range(2, 12)},
        **{f"visit{k}": zero() for k in days.VISITS},
    }


def replay():
    _, source = c.group()
    chosen = set(selection())
    groups = {}
    included = Counter()
    months = {t: (c.EPOCH + timedelta(minutes=t + 600)).month for t in c.GRID}
    for fuel in c.FUELS:
        group = empty()
        groups[fuel] = group
        for raw in source[fuel].values():
            rows = c.timeline(raw, Counter())
            times = [at for at, _ in rows]
            for t in c.GRID:
                h = c.enroll(rows, times, t)
                if isinstance(h, str):
                    continue
                included[fuel] += 1
                if len(h) == 1 or h[-1][0] <= t - c.SPAN:
                    continue
                end = t + max(days.VISITS)
                gap = end + max(days.LAGS) + 1
                a = bisect_right(times, end)
                for at, p in rows[a : bisect_right(times, gap - 1, a)]:
                    if p is None:
                        gap = at
                        break
                    if p != h[-1][1]:
                        h.append((at, p))
                for delay, cut, sample in events(h, t, gap):
                    for tag in (
                        "all",
                        "sample" if t in chosen and fuel == "Unleaded" else "other",
                        f"cut{cut}",
                        f"hour{(t + 600) // 60 % 24}",
                        f"month{months[t]}",
                        f"visit{delay}",
                    ):
                        add(group[tag], sample)
    return {
        "groups": groups,
        "included": dict(included),
        "lags": list(days.LAGS),
        "columns": list(KEYS),
        "sources": bindings(),
    }


def audit(payload):
    require(payload["sources"] == bindings())
    require(payload["lags"] == list(days.LAGS) and payload["columns"] == list(KEYS))
    ref = c.read()["fuels"]
    require(payload["included"] == {f: ref[f]["stats"]["included"] for f in c.FUELS})
    require(set(payload["groups"]) == set(c.FUELS))
    for panels in payload["groups"].values():
        require(set(panels) == set(empty()))
        for tag, panel in panels.items():
            require(len(panel) == len(days.LAGS))
            for lag, row in zip(days.LAGS, panel, strict=True):
                require(
                    len(row) == COLUMNS and all(type(x) is int and x >= 0 for x in row)
                )
                require(sum(row[:5]) == sum(panel[0][:5]))
                require(row[5] <= row[0] and row[6] <= row[5] and row[10] <= row[0])
                for p in (6, 10):
                    require(row[p] == sum(row[p + 1 : p + 4]))
                    if lag <= EARLY:
                        require(row[p] == 0)
                if tag.startswith("visit") and tag != "visit0":
                    require(row[0] == 0)
        for prefix in ("cut", "hour", "month", "visit", ""):
            subtotal = zero()
            for tag, panel in panels.items():
                if (
                    (tag in ("sample", "other"))
                    if not prefix
                    else tag.startswith(prefix)
                ):
                    add(subtotal, panel)
            require(subtotal == panels["all"])
    require(payload["groups"]["Diesel"]["sample"] == zero())
    reference = zero()
    for r in json.loads(WIRE.read_bytes())["runs"]:
        if r["method"] == "mixed" and r["group"] == "shared":
            add(reference, r["costs"])
    require(
        [row[:5] for row in reference]
        == [row[:5] for row in payload["groups"]["Unleaded"]["sample"]]
    )
    return payload


def read():
    raw = FILE.read_bytes()
    require(c.sha(raw) == PIN)
    data = json.loads(raw)
    require(c.encode(data) == raw)
    return audit(data)


if __name__ == "__main__":
    require(sys.argv[1:] in ([], ["--replay"], ["--measure"]))
    if sys.argv[1:] == ["--measure"]:
        require(not FILE.exists())
        data = audit(replay())
        body = c.encode(data)
        with FILE.open("xb") as dest:
            dest.write(body)
        print("PIN", c.sha(body))
    else:
        data = read()
        if sys.argv[1:]:
            require(c.encode(replay()) == c.encode(data))
    print("lags", *days.LAGS, "columns", *KEYS)
    for fuel, panels in data["groups"].items():
        for k in ("all", "sample", "other"):
            print(fuel, k, panels[k])
