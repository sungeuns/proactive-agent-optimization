"""A cap-independent history of the cheaper of two simultaneously observed offers."""

import argparse
import json
import struct
import zlib
from collections import Counter
from hashlib import sha256
from pathlib import Path

from . import catch_renew_rival_gain as comparison
from .catch_renew_rival_asin import need

base = comparison.base
OUT = base.OUT.with_name("catch-renew-rival-joint.json")
PIN = "c03e6df1d17c882ad5e475a136dd7746a4b49cd75984a12b19945592c4747b65"
KINDS = ("pairChanges", "groupChanges", "pairPeaks", "pastPeaks", "groupPeaks")
HEADER = struct.Struct(">2sBBIIIII")
POINT = struct.Struct(">BI")
COUNTS = (
    "cases",
    "true",
    "joint",
    "same",
    "pastSame",
    "unsafe",
    "unsafeFalse",
    "lastTie",
)


def source():
    old = comparison.evidence()
    return comparison.sources(old) | {
        "note": "Anonymous counts only. Complete eight-slot panels. One pair frozen at enrollment. Synthetic response bytes, DEFLATE in zlib at level 6.",
        "gainReader": sha256(Path(comparison.__file__).read_bytes()).hexdigest(),
        "runtime": zlib.ZLIB_RUNTIME_VERSION,
    }


def peaks(values):
    """Keep later ties, using the final total as a threshold floor."""
    high = values[-1]
    rows = []
    for index in range(len(values) - 2, -1, -1):
        if values[index] > high:
            high = values[index]
            rows.append((index, high))
    return rows


def changes(values):
    return [(j, values[j]) for j in range(6, -1, -1) if values[j] != values[j + 1]]


def expand(now, points):
    restored = [now] * 8
    k = 7
    for j, amount in points:
        need(0 <= j < k and amount != restored[k])
        restored[: j + 1] = [amount] * (j + 1)
        k = j
    return tuple(restored)


def encode(kind, anchor, pair_id, current, tables):
    data = bytearray(
        HEADER.pack(b"OW", 1, KINDS.index(kind), anchor, pair_id, 1, *current)
    )
    for table in tables:
        data.append(len(table))
        for point in table:
            data.extend(POINT.pack(*point))
    return bytes(data)


def decode(raw):
    need(len(raw) >= HEADER.size)
    magic, version, tag, anchor, pair_id, scope, a, b = HEADER.unpack_from(raw)
    need(
        magic == b"OW" and version == scope == 1 and tag < len(KINDS) and min(a, b) > 0
    )
    kind = KINDS[tag]
    pos = HEADER.size
    tables = []
    for stream in range(1 if kind.startswith("group") else 2):
        need(pos < len(raw) and raw[pos] <= 7)
        size = raw[pos]
        pos += 1
        table = []
        limit = min(a, b) if kind.startswith("group") else (a, b)[stream]
        if kind == "pastPeaks":
            limit = 0
        for _ in range(size):
            need(pos + POINT.size <= len(raw))
            index, value = POINT.unpack_from(raw, pos)
            need(value > 0 and index < (table[-1][0] if table else 7))
            need(value > limit if kind.endswith("Peaks") else value != limit)
            limit = value
            table.append((index, value))
            pos += POINT.size
        tables.append(table)
    need(pos == len(raw))
    return kind, anchor, pair_id, (a, b), tables


def records(rows):
    a, b = zip(*rows, strict=True)
    cheapest = tuple(map(min, rows))
    return {
        "pairChanges": [changes(a), changes(b)],
        "groupChanges": [changes(cheapest)],
        "pairPeaks": [peaks(a), peaks(b)],
        "pastPeaks": [peaks(a[:-1] + (0,)), peaks(b[:-1] + (0,))],
        "groupPeaks": [peaks(cheapest)],
    }


def aligned(tables):
    a, b = map(dict, tables)
    return sorted(((j, min(a[j], b[j])) for j in a.keys() & b.keys()), reverse=True)


def witness(table, start, cap):
    for j, value in table:
        if j >= start and value > cap:
            return j
    return None


def audit(rows, tables):
    for values, table in zip(
        zip(*rows, strict=True), tables["pairChanges"], strict=True
    ):
        need(expand(values[-1], table) == values)
    need(expand(min(rows[-1]), tables["groupChanges"][0]) == tuple(map(min, rows)))


def evaluate(rows, tables, main, sweep):
    joint = tables["groupPeaks"][0]
    same = aligned(tables["pairPeaks"])
    past = aligned(tables["pastPeaks"])
    baseline = max(rows[0])
    now = min(rows[-1])
    caps = {0}
    for pair in rows:
        for x in pair:
            caps.update((x - 1, x))
    need(baseline in caps)
    for start in range(7):
        pre = rows[start:-1]
        unsafe = min(max(seq) for seq in zip(*pre, strict=True))
        need(
            unsafe
            == min(
                max(value for j, value in t if j >= start) for t in tables["pastPeaks"]
            )
        )
        for cap in caps:
            target = None
            if cap >= now:
                for j in range(6, start - 1, -1):
                    if rows[j][0] > cap and rows[j][1] > cap:
                        target = j
                        break
            proof = witness(joint, start, cap) if now <= cap else None
            need(proof == target)
            yes = target is not None
            matched = now <= cap and witness(same, start, cap) is not None
            plain = now <= cap and witness(past, start, cap) is not None
            separate = now <= cap < unsafe
            need(matched <= plain <= yes <= separate)
            for counter in [sweep, main] if not start and cap == baseline else [sweep]:
                counter["cases"] += 1
                counter["true"] += yes
                counter["joint"] += proof is not None
                counter["same"] += matched
                counter["pastSame"] += plain
                counter["unsafe"] += separate
                counter["unsafeFalse"] += separate and not yes
                counter["lastTie"] += yes and rows[-1][0] == rows[-1][1]


def measure():
    main = Counter(dict.fromkeys(COUNTS, 0))
    sweep = main.copy()
    wire = {name: Counter(rows=0, plain=0, compressed=0, batch64=0) for name in KINDS}
    batches = {name: bytearray() for name in KINDS}
    pairs = 0
    for slots in base.archive.products():
        for start in base.BLOCKS:
            if start not in slots:
                continue
            keys = base.pair(slots[start][1])
            if not keys:
                continue
            rows, reason = base.follow(slots, start, keys)
            if reason != "full":
                continue
            pairs += 1
            original = records(rows)
            tables = {}
            for kind, table in original.items():
                args = (kind, start * 3600, pairs, rows[-1], table)
                packet = encode(*args)
                decoded = decode(packet)
                need(decoded == args)
                tables[kind] = decoded[-1]
                cost = wire[kind]
                cost["rows"] += sum(map(len, table))
                cost["plain"] += len(packet)
                cost["compressed"] += len(zlib.compress(packet, 6))
                batches[kind].extend(packet)
                if pairs % 64 == 0:
                    cost["batch64"] += len(zlib.compress(batches[kind], 6))
                    batches[kind].clear()
            audit(rows, tables)
            evaluate(rows, tables, main, sweep)
    for name, remain in batches.items():
        if remain:
            wire[name]["batch64"] += len(zlib.compress(remain, 6))
    return {"source": source(), "main": dict(main), "sweep": dict(sweep), "wire": wire}


def validate(data):
    prior = comparison.evidence()["comparisons"]["higher"]["resume"]["7"]
    expected = source()
    need(set(data["source"]) == set(expected))
    need(all(data["source"][k] == v for k, v in expected.items() if k != "runtime"))
    primary = data["main"]
    for k, v in (
        ("cases", "windows"),
        ("true", "target"),
        ("unsafe", "twoPeaks"),
        ("unsafeFalse", "peaksFalse"),
    ):
        need(primary[k] == prior[v])
    for counter in (primary, data["sweep"]):
        need(
            set(counter) == set(COUNTS)
            and all(type(x) is int and x >= 0 for x in counter.values())
        )
        need(
            counter["same"]
            <= counter["pastSame"]
            <= counter["true"]
            == counter["joint"]
        )
        need(
            counter["true"] + counter["unsafeFalse"]
            == counter["unsafe"]
            <= counter["cases"]
        )
        need(counter["lastTie"] <= counter["true"])
    need(
        data["sweep"]["cases"] % 7 == 0
        and data["sweep"]["cases"] >= primary["cases"] * 7
    )
    need(set(data["wire"]) == set(KINDS))
    for kind, cost in data["wire"].items():
        n = 1 if kind.startswith("group") else 2
        need(
            set(cost) == {"rows", "plain", "compressed", "batch64"}
            and all(type(v) is int and v > 0 for v in cost.values())
        )
        need(
            cost["plain"]
            == primary["cases"] * (HEADER.size + n) + POINT.size * cost["rows"]
        )
        need(cost["rows"] <= 7 * n * primary["cases"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    raw = OUT.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    data = json.loads(raw)
    validate(data)
    if args.replay:
        need(data == measure())
    print("Joint history", data["main"], data["sweep"]["cases"], "boundary comparisons")


if __name__ == "__main__":
    main()
