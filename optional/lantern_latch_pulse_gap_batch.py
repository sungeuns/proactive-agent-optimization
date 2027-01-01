"""Test the incremental price evidence on trusted weekly catalog batches.

This experimental codec assumes already authenticated, ordered, complete
endpoints and a known set of eligible items. It grants no permission to act.
"""

import argparse
import hashlib
import json
from bisect import bisect_right

from tools.lantern_latch_pulse_pace_hint import _put, _take
from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_hint as h

field, source = h.field, h.source
STEM = "lantern-latch-pulse-gap-batch"
PLAN = source.ROOT / "research" / (STEM + "-plan.ko.md")
FILE = source.ROOT / "results/measured" / (STEM + ".json")
PLAN_SHA = "09c59ca877eb2888a59bf77b5a1584ea821f2d56c564734ceb8cdbed9ebe7f20"
PIN = "ae8a21b6aab83a1667ca362d886fd9f629488e894cf4d056af6e7d5668ae67ba"
WIDTHS = (1, 10, 100)
KINDS = ("none", "nibble", "exact", "sparse")
LIMIT = 10**12


def _shape(kind, count):
    require(type(count) is int and 0 <= count <= 2000)
    require(kind in KINDS[1:])
    return {"exact": 0, "sparse": 1, "nibble": 4}[kind]


def encode(kind, values):
    """Excesses in the mutually known order of products with interior quotes."""
    require(type(values) in (list, tuple))
    bits = _shape(kind, len(values))
    body = bytearray((len(values) * bits + 7) // 8)
    for i, value in enumerate(values):
        require(type(value) is int and 0 <= value < LIMIT)
        if bits:
            tag = min(value, (1 << bits) - 1)
            body[i * bits // 8] |= tag << (i * bits % 8)
        if bits == 0 or (bits == 1 and value):
            _put(body, value)
    return bytes(body)


def decode(kind, raw, count):
    bits = _shape(kind, count)
    pos = (bits * count + 7) // 8
    require(type(raw) is bytes and pos <= len(raw) <= pos + 6 * count)
    used = bits * count % 8
    if used:
        require(raw[pos - 1] >> used == 0)
    values = []
    for i in range(count):
        value = 0
        if bits:
            value = (raw[i * bits // 8] >> (i * bits % 8)) & ((1 << bits) - 1)
        if bits == 0 or (bits == 1 and value):
            value, pos = _take(raw, pos)
            require(bits == 0 or value > 0)
        values.append(value)
    require(pos == len(raw))
    return values


def blank():
    return {
        "groups": 0,
        "found": 0,
        "arms": {kind: {"body": 0, "requests": 0, "with64": 0} for kind in KINDS},
    }


def visits(times, prices):
    cap = prices[0] - 20
    start = field.base.START
    left = bisect_right(times, start) - 1
    for at in range(start + source.WEEK, field.base.END + 1, source.WEEK):
        right = bisect_right(times, at, left) - 1
        x, y = prices[left], prices[right]
        m = max(0, right - left - 1)
        excess = max(prices[left : right + 1]) - max(x, y)
        active = y <= cap and any(v > cap for v in prices[left:right])
        yield (x, y, m, cap), excess, active
        left = right


def compare(row, group):
    eligible = [delta for (_, _, m, _), delta, _ in group if m]
    packed = {kind: encode(kind, eligible) for kind in KINDS[1:]}
    delivered = {k: decode(k, v, len(eligible)) for k, v in packed.items()}
    require(delivered["exact"] == eligible == delivered["sparse"])
    require(delivered["nibble"] == [min(15, d) for d in eligible])
    row["groups"] += 1
    row["found"] += sum(truth for _, _, truth in group)
    for kind, arm in row["arms"].items():
        seen = iter(delivered.get(kind, ()))
        answer = []
        for ends, _, _ in group:
            signal = next(seen) if kind != "none" and ends[2] else 0
            answer.append(h.decide(kind, *ends, signal))
        size = len(packed.get(kind, b""))
        fetch = None in answer
        if fetch:
            size += len(packed["sparse"])
            fallback = iter(delivered["sparse"])
            for i, (ends, _, _) in enumerate(group):
                if ends[2]:
                    value = next(fallback)
                    if answer[i] is None:
                        answer[i] = h.decide("sparse", *ends, value)
        require(all(a is truth for a, (_, _, truth) in zip(answer, group, strict=True)))
        arm["body"] += size
        arm["requests"] += fetch
        arm["with64"] += size + 64 * fetch


def panel(year):
    support = dict.fromkeys(field.SUPPORT, 0)
    rows = {str(k): blank() for k in WIDTHS}
    buffers = {k: [] for k in WIDTHS}
    for times, prices in field.histories(year, h.YEARS[year], support):
        values = tuple(visits(times, prices))
        for k, buffer in buffers.items():
            buffer.append(values)
            if len(buffer) == k:
                for group in zip(*buffer, strict=True):
                    compare(rows[str(k)], group)
                buffer.clear()
    for k, buffer in buffers.items():
        for group in zip(*buffer, strict=True):
            compare(rows[str(k)], group)
    return rows


def totals(doc, width, years=tuple(field.PANELS)):
    result = blank()
    for year in years:
        row = doc["panels"][year][str(width)]
        for key in ("groups", "found"):
            result[key] += row[key]
        for name, arm in result["arms"].items():
            for k in arm:
                arm[k] += row["arms"][name][k]
    return result


def check(doc):
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == doc["plan"] == PLAN_SHA)
    require(doc["credit"] == h.CREDIT and doc["panels"].keys() == h.YEARS.keys())
    reference = h.read()
    for year, rows in doc["panels"].items():
        expected = h.totals(reference, years=(year,))
        n = reference["panels"][year]["support"]["selected"]
        require(set(rows) == set(map(str, WIDTHS)))
        for width in WIDTHS:
            row = rows[str(width)]
            require(row["groups"] == 24 * ((n + width - 1) // width))
            require(
                row["found"] == expected["found"] and set(row["arms"]) == set(KINDS)
            )
            for kind, arm in row["arms"].items():
                field.base.counts(arm, ("body", "requests", "with64"))
                require(arm["with64"] == arm["body"] + 64 * arm["requests"])
                probes = expected["arms"][kind]["probes"]
                require(arm["requests"] <= probes <= width * arm["requests"])
                require(arm["requests"] <= row["groups"])
                if kind == "exact":
                    require(arm["body"] == expected["arms"][kind]["bits"] // 8)
                if kind == "sparse":
                    require(arm["body"] >= expected["arms"][kind]["bytes64"])
            require(
                row["arms"]["nibble"]["requests"] <= row["arms"]["none"]["requests"]
            )


def measure():
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == PLAN_SHA)
    doc = {
        "plan": PLAN_SHA,
        "credit": h.CREDIT,
        "panels": {y: panel(y) for y in h.YEARS},
    }
    check(doc)
    return doc


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    require(hashlib.sha256(raw).hexdigest() == PIN and field.base.canonical(doc) == raw)
    check(doc)
    return doc


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--measure", action="store_true")
    actions.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.measure:
        data = field.base.canonical(measure())
        require(FILE.resolve() == FILE)
        with FILE.open("xb") as out:
            out.write(data)
        print(hashlib.sha256(data).hexdigest())
    else:
        saved = read()
        if args.replay:
            require(measure() == saved)
        print("Verified packed evidence at three catalog widths.")
