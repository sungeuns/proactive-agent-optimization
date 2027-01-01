"""Replay price-only payload costs over already examined PriceCatcher months."""

import argparse
import json
import sys
from datetime import datetime, timezone

from tools import lantern_latch_pulse_pace_direct as direct
from tools import lantern_latch_pulse_pace_hint as hint
from tools.sale_times import require, unique

from . import lantern_latch_pulse_pace_calendar as calendar

q = calendar.q
STEM = "lantern-latch-pulse-pace-cost"
PLAN = q.ROOT / "research" / f"{STEM}-plan.ko.md"
FILE = q.BASE / f"{STEM}.json"
PLAN_SHA = "1bf25b7a4e7d0df01205205ec5962320aa3065faff8bb49b5a33f79d4d69393a"
PIN = "0e5a9daef5b612db63db8535751c99d3810a4829117c59c13d9bb318b281b7f2"
PANELS = calendar.PANELS
CREDIT = calendar.CREDIT | {
    "changes": "Replayed synchronized positive prices using four price encodings and simulated caps, delays and losses. Times are size placeholders. No delivery or user data.",
}
DAY = 86400000
KEYS = tuple(str(i) for i in range(10))
ARMS = ("full", "changed", "delta", "direct", "lost", "late")
METRICS = ("frames", "bytes", "with64", "found", "missed", "wrong")


def delta(seq, old, new):
    """Sorted absolute updates in the established order. Silence is free."""
    require(len(old) == len(new))
    updates = [(i, v) for i, v in enumerate(new) if v != old[i]]
    if not updates:
        return b""
    out = bytearray(b"D")
    hint._put(out, seq)
    hint._put(out, len(updates))
    for index, value in updates:
        hint._put(out, index)
        hint._put(out, value)
    return bytes(out)


def apply_delta(seq, prior, payload):
    if not payload:
        return prior
    require(payload[:1] == b"D")
    t, pos = hint._take(payload, 1)
    count, pos = hint._take(payload, pos)
    require(t == seq and 0 < count <= len(prior))
    current = list(prior)
    last = -1
    for _ in range(count):
        index, pos = hint._take(payload, pos)
        value, pos = hint._take(payload, pos)
        require(last < index < len(prior) and value > 0 and value != prior[index])
        current[index] = value
        last = index
    require(pos == len(payload))
    return tuple(current)


def blank():
    return {
        "groups": 0,
        "episodes": 0,
        "arms": {name: dict.fromkeys(METRICS, 0) for name in ARMS},
    }


def record(row, size, cases, found):
    require(found.items() <= cases.items())
    row["frames"] += bool(size)
    row["bytes"] += size
    row["with64"] += size + 64 * bool(size)
    row["found"] += len(found)
    row["missed"] += len(cases) - len(found)


def crossings(old, new, caps):
    return {k: new[k] for k, cap in caps.items() if new[k] <= cap < old[k]}


def assess(result, first, days, block):
    require(
        len(block) == 10 and len(days) == 25 and all(len(row) == 25 for row in block)
    )
    require(tuple(sorted(set(days))) == tuple(days))
    caps = {k: row[0] * 95 // 100 for k, row in zip(KEYS, block, strict=True)}
    prices = list(zip(*block, strict=True))
    old = dict(zip(KEYS, prices[4], strict=True))
    state = {"full": old, "changed": old, "delta": old}
    prior = prices[4]
    frames = 0
    arms = result["arms"]
    result["groups"] += 1
    for t in range(6, 26):
        at = first + (days[t - 1] - 1) * DAY
        header = direct.stamp(at, at + DAY)
        values = prices[t - 1]
        now = dict(zip(KEYS, values, strict=True))
        cases = crossings(old, now, caps)
        result["episodes"] += len(cases)
        full = header + direct.totals(t, values)
        updates = delta(t, prices[t - 2], values)
        diff = header + updates if updates else b""
        prior = apply_delta(t, prior, diff[16:])
        unpacked = direct.unpack(t, KEYS, full[16:])
        received = {
            "full": (unpacked, len(full)),
            "changed": (unpacked, len(full)) if now != old else (state["changed"], 0),
            "delta": (dict(zip(KEYS, prior, strict=True)), len(diff)),
        }
        for name, (current, size) in received.items():
            require(current == now)
            found = crossings(state[name], current, caps)
            record(arms[name], size, cases, found)
            state[name] = current

        body = direct.encode(t, at, at + DAY, old, now)
        exact = {}
        if body:
            frames += 1
            when, until, items = direct.candidates(KEYS, caps, t, body)
            require((when, until) == (at, at + DAY))
            for k, item in items.items():
                require(item["origin"] == item["through"] == t)
                exact[k] = item["total"]
        require(exact == cases)
        record(arms["direct"], len(body), cases, exact)
        record(arms["lost"], len(body), cases, exact if frames % 10 else {})
        late = {k: v for k, v in exact.items() if t < 25 and prices[t][int(k)] == v}
        record(arms["late"], len(body), cases, late)
        old = now


def measure():
    require(q.digest(PLAN.read_bytes()) == PLAN_SHA)
    panels = {}
    for name, (month, _) in PANELS.items():
        print(name, file=sys.stderr, flush=True)
        panel = blank()
        year, num = map(int, month.split("-"))
        first = int(datetime(year, num, 1, tzinfo=timezone.utc).timestamp()) * 1000
        support, blocks, _ = calendar.groups(name)
        for days, block in blocks:
            assess(panel, first, days, block)
        require(panel["groups"] == support["groups"])
        panels[name] = panel
    return {"plan": PLAN_SHA, "credit": CREDIT, "panels": panels}


def totals(doc, keys=tuple(PANELS)):
    result = blank()
    for key in keys:
        panel = doc["panels"][key]
        result["groups"] += panel["groups"]
        result["episodes"] += panel["episodes"]
        for arm, metrics in panel["arms"].items():
            for k, v in metrics.items():
                result["arms"][arm][k] += v
    return result


def check(doc):
    require(q.digest(PLAN.read_bytes()) == PLAN_SHA == doc["plan"])
    require(doc["credit"] == CREDIT and doc["panels"].keys() == PANELS.keys())
    previous = calendar.read()["panels"]
    for key, panel in doc["panels"].items():
        prior = previous[key]
        groups, episodes, arms = panel["groups"], panel["episodes"], panel["arms"]
        require(groups == prior["support"]["groups"] and episodes == prior["episodes"])
        require(set(arms) == set(ARMS))
        require(arms["full"]["frames"] == 20 * groups)
        require(
            arms["changed"]["frames"]
            == arms["delta"]["frames"]
            >= arms["direct"]["frames"]
        )
        source = prior["arms"]["range"]
        require(arms["direct"]["frames"] == source["signals"])
        require(
            arms["direct"]["bytes"] == source["hint_bytes"] + 16 * source["signals"]
        )
        for name, row in arms.items():
            require(
                set(row) == set(METRICS)
                and all(type(v) is int and v >= 0 for v in row.values())
            )
            require(row["wrong"] == 0 and row["found"] + row["missed"] == episodes)
            require(row["frames"] <= groups * 20 and row["bytes"] >= 18 * row["frames"])
            require(row["with64"] == row["bytes"] + 64 * row["frames"])
            if name in ("lost", "late"):
                require(
                    all(
                        row[k] == arms["direct"][k]
                        for k in ("frames", "bytes", "with64")
                    )
                )
            else:
                require(row["missed"] == 0)


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    require(q.digest(raw) == PIN and q.canonical(doc) == raw)
    check(doc)
    return doc


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    saved = read()
    if parser.parse_args().replay:
        require(measure() == saved)
    print(totals(saved))
