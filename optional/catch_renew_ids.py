"""Price-free pointers for a public market feed. Every private check is still charged."""

import argparse
import gzip
import json
import subprocess
import sys
import zlib
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from . import catch_renew_cohort as base

p, cal, check, encode = base.p, base.cal, base.check, base.encode
PLAN = base.PLAN.with_name("catch-renew-ids-plan.ko.md")
FILE = base.FILE.with_name("catch-renew-ids.json")
PIN = "5ddd86975ba91b4bd06cabdda9625bb5472830244ba17c4e754d08934830d5f9"
RESULT = "f1de5316fe889d481ccbcb7cf9da5f35c495a7f75ac4931021eee2112cc2fee0"
KINDS = ("rich", "ids", "delta")
LIMIT = 2**53 - 1


def number(n):
    check(type(n) is int and 0 <= n <= LIMIT)
    b = bytearray()
    while n >= 128:
        b.append(128 | (n & 127))
        n >>= 7
    b.append(n)
    return bytes(b)


def pack(market, start, plates):
    check(market in cal.MARKETS and 1 <= len(plates) <= 14)
    out = bytearray(
        b"OW1" + market.encode("ascii") + number(start) + number(len(plates))
    )
    last = 0
    for index, (left, right, events) in enumerate(plates, start):
        check(last < left <= right)
        last = right
        out += number(left) + number(right) + number(len(events))
        prev = 0
        for sku, normal in events:
            check(
                type(sku) is int
                and prev < sku <= LIMIT
                and type(normal) is int
                and 0 <= normal < index
            )
            out += number(sku - prev) + number(index - normal)
            prev = sku
    return bytes(out)


def unpack(raw, market, start, length):
    check(
        type(raw) is bytes
        and market in cal.MARKETS
        and raw.startswith(b"OW1" + market.encode("ascii"))
    )
    pos = 5

    def take():
        nonlocal pos
        value = 0
        for shift in range(0, 56, 7):
            check(pos < len(raw))
            v = raw[pos]
            pos += 1
            value |= (v & 127) << shift
            if v < 128:
                check(value <= LIMIT and (not shift or v > 0))
                return value
        raise ValueError("oversized integer")

    check(take() == start and take() == length and 1 <= length <= 14)
    out = []
    previous = 0
    for index in range(start, start + length):
        left, right, count = take(), take(), take()
        check(previous < left <= right and count <= (len(raw) - pos) // 2)
        previous = right
        sku = 0
        events = []
        for _ in range(count):
            delta, age = take(), take()
            check(delta > 0 and sku + delta <= LIMIT and 0 < age <= index)
            sku += delta
            events.append([sku, index - age])
        out.append([left, right, events])
    check(pos == len(raw))
    return out


def windows(length, k):
    """Rolling windows over all k initial offsets, including every nonempty tail."""
    check(1 <= k <= length)
    for boundary in range(length + k - 1):
        yield max(0, boundary - k + 1), min(boundary + 1, length), boundary >= length


def measure_windows(cc, rich, ids, k):
    out = {"calls": 0, "tails": 0, "plates": 0, "signals": 0}
    for fmt in KINDS:
        out[fmt] = {"raw": 0, "gzip": 0, "tail_gzip": 0}
    for begin, end, tail in windows(len(ids), k):
        blocks = ids[begin:end]
        out["calls"] += 1
        out["tails"] += int(tail)
        out["plates"] += len(blocks)
        out["signals"] += sum(len(b[2]) for b in blocks)
        forms = {
            "rich": base.compact(rich[begin] if len(blocks) == 1 else rich[begin:end]),
            "ids": base.compact([1, cc, begin, blocks]),
            "delta": pack(cc, begin, blocks),
        }
        for fmt, raw in forms.items():
            zipped = gzip.compress(raw, compresslevel=6, mtime=0)
            restored = gzip.decompress(zipped)
            check(raw == restored)
            if fmt == "delta":
                check(unpack(restored, cc, begin, len(blocks)) == blocks)
            elif fmt == "ids":
                check(json.loads(restored) == [1, cc, begin, blocks])
            result = out[fmt]
            result["raw"] += len(raw)
            result["gzip"] += len(zipped)
            if tail:
                result["tail_gzip"] += len(zipped)
    return out


def independent(memory, rows, plate):
    """Walk prior observations first, then replace the remaining regular prices."""
    events = {}
    for key, (price, stamp) in list(memory.items()):
        value = rows.get(key, 0)
        if 0 < value < price:
            events[key] = stamp
        if value < price:
            del memory[key]
    for key, value in rows.items():
        if value < 0:
            memory[key] = (-value, plate)
    return events


def extract(name):
    lab = base.h.PANEL[name]
    files = lab.metadata()
    intervals = [[cal.stamp(f["start"]), cal.stamp(f["end"])] for f in files]
    ref = json.loads(base.FILE.read_bytes())["panels"][name]
    saved = json.loads(base.cost.FILE.read_bytes())["panels"][name]["feeds"]
    audit = Counter(rows=0, invalid=0, repeated=0)
    state, other, paths = {}, {}, {}
    rich = [[] for _ in cal.MARKETS]
    ids = [[] for _ in cal.MARKETS]
    for i, file in enumerate(files):
        rows = cal.read(file, audit, lab.DATA)
        nxt, events = p.emit(state, rows, i)
        check(independent(other, rows, i) == events and nxt == other)
        left, right = intervals[i]
        for m, cc in enumerate(cal.MARKETS):
            rich[m].append([left, right, [[cc, []]]])
            ids[m].append([left, right, []])
        for key, stamp in sorted(events.items()):
            sku, m = divmod(key, 8)
            check(state[key][1] == stamp < i and 0 < rows[key] < state[key][0])
            rich[m][-1][2][0][1].append(
                [str(sku), rows[key], state[key][0], *intervals[stamp]]
            )
            ids[m][-1][2].append([sku, stamp])
        state = nxt
        # Recreate the registration anchor and stop at the first missing plate.
        for key, (start, values, alerts) in paths.items():
            if values[-1]:
                values.append(rows.get(key, 0))
                if events.get(key, -1) > start:
                    alerts.append(i - start)
        for key, value in rows.items():
            if value > 0 and key not in paths:
                paths[key] = (i, [value], [])
        if (i + 1) % 25 == 0:
            print(name, i + 1, "plates", flush=True)
    check(dict(audit) == ref["audit"])
    regions = {}
    stamps = [v[1] for v in intervals]
    for m, cc in enumerate(cal.MARKETS):
        group = {key: path for key, path in paths.items() if key % 8 == m}
        expected = ref["regions"][cc]
        check(base.cohorts(group, stamps, name + "/" + cc) == expected["lists"])
        result = {str(k): measure_windows(cc, rich[m], ids[m], k) for k in base.WAIT}
        check(result["1"]["signals"] == expected["signals"])
        for key in ("gzip", "raw"):
            check(result["1"]["rich"][key] == saved[cc][key])
        regions[cc] = result
        print(name, cc, "checked", flush=True)
    return regions


def season(name):
    # Isolate the large panel dictionaries. No file or process receives raw SKU data.
    worker = (
        "import contextlib,json,sys; from optional.catch_renew_ids import extract\n"
        "with contextlib.redirect_stdout(sys.stderr): out=extract(sys.argv[1])\n"
        "print(json.dumps(out))"
    )
    result = subprocess.run(
        [sys.executable, "-B", "-c", worker, name],
        cwd=cal.ROOT,
        stdout=subprocess.PIPE,
        check=True,
        timeout=400,
    )
    return json.loads(result.stdout)


def replay():
    check(cal.digest(PLAN) == PIN)
    base.verify()
    names = list(base.h.PANEL)
    with ThreadPoolExecutor(max_workers=2) as pool:
        panels = dict(zip(names, pool.map(season, names), strict=True))
    return {
        "plan": PIN,
        "cohort": base.RESULT,
        "zlib": zlib.ZLIB_RUNTIME_VERSION,
        "panels": panels,
    }


def measure():
    check(not FILE.exists())
    doc = replay()
    with FILE.open("xb") as f:
        f.write(encode(doc))
    print(cal.digest(FILE), flush=True)


def validate(doc):
    check(set(doc) == {"plan", "cohort", "zlib", "panels"})
    check(doc["plan"] == PIN == cal.digest(PLAN) and doc["cohort"] == base.RESULT)
    check(isinstance(doc["zlib"], str) and doc["zlib"])
    check(doc["panels"].keys() == base.h.PANEL.keys())
    base.verify()
    ledger = json.loads(base.FILE.read_bytes())["panels"]
    feeds = json.loads(base.cost.FILE.read_bytes())["panels"]
    rows = []
    for name, markets in doc["panels"].items():
        check(set(markets) == set(cal.MARKETS))
        for cc, series in markets.items():
            source = feeds[name]["feeds"][cc]
            n = source["bodies"]
            check(set(series) == {str(k) for k in base.WAIT})
            for k in base.WAIT:
                values = series[str(k)]
                check(set(values) == {"calls", "tails", "plates", "signals", *KINDS})
                for field, expected in (
                    ("calls", n + k - 1),
                    ("tails", k - 1),
                    ("plates", n * k),
                    ("signals", source["signals"] * k),
                ):
                    check(type(values[field]) is int and values[field] == expected)
                for fmt in KINDS:
                    item = values[fmt]
                    check(set(item) == {"raw", "gzip", "tail_gzip"})
                    check(
                        all(type(v) is int and 0 <= v <= 10**10 for v in item.values())
                    )
                    check(
                        item["raw"] > 0
                        and 20 * values["calls"]
                        <= item["gzip"]
                        <= item["raw"] + values["calls"] * 80
                    )
                    check(20 * (k - 1) <= item["tail_gzip"] <= item["gzip"] - 20 * n)
                    if k == 1:
                        check(item["tail_gzip"] == 0)
                        if fmt == "rich":
                            check(
                                item["raw"] == source["raw"]
                                and item["gzip"] == source["gzip"]
                            )
            rows.append((ledger[name]["regions"][cc], series))
    return rows


def fee(series, k, kind):
    """All k phases: one market subscription per host. The old wire never batches."""
    if kind == "old":
        return k * fee(series, 1, "rich")
    check(kind in KINDS)
    record = series[str(k)]
    return record[kind]["gzip"] + base.OVERHEAD * record["calls"]


def outcome(rows, width, size, k, kind, share):
    verify = wire = 0
    host_groups = max(base.HOSTS) // size
    ratios = {str(p): [] for p in base.PERIOD}
    for market, history in rows:
        cluster = market["lists"][str(width)]["hosts"][str(size if share else 1)]
        checks = base.bill(cluster[str(k)])
        feed = host_groups * fee(history, k, kind)
        verify += checks
        wire += feed
        for step in base.PERIOD:
            ratios[str(step)].append(
                (k * base.bill(cluster["periodic"]), step * (checks + feed))
            )
    return {
        "checks": verify,
        "feed": wire,
        "bytes": wire + verify,
        "denominator": len(rows) * max(base.HOSTS) * k,
        "relative": {
            p: {
                "ratio": round(
                    sum(x for x, y in points) / sum(y for x, y in points), 5
                ),
                "wins": sum(x >= y for x, y in points),
                "tenfold": sum(x >= 10 * y for x, y in points),
            }
            for p, points in ratios.items()
        },
    }


def report(doc):
    rows = validate(doc)
    result = {"feeds": {}, "profiles": {}}
    for k in base.WAIT:
        result["feeds"][str(k)] = {
            "calls": sum(series[str(k)]["calls"] for _, series in rows),
            "trailing_calls": sum(series[str(k)]["tails"] for _, series in rows),
            "delta_trailer": sum(
                series[str(k)]["delta"]["tail_gzip"]
                + base.OVERHEAD * series[str(k)]["tails"]
                for _, series in rows
            ),
            "denominator": len(rows) * k,
            "bytes": {
                kind: sum(fee(series, k, kind) for _, series in rows)
                for kind in ("old", *KINDS)
            },
        }
    for width in base.WATCH:
        grade = cal.combine(
            [market["lists"][str(width)]["grade"] for market, _ in rows]
        )
        result["profiles"][str(width)] = {"grade": grade}
        for key, share in (("pool", True), ("feed_only", False)):
            result["profiles"][str(width)][key] = {
                str(size): {
                    str(k): {
                        kind: outcome(rows, width, size, k, kind, share)
                        for kind in ("old", *KINDS)
                    }
                    for k in base.WAIT
                }
                for size in base.HOSTS
            }
    return result


def verify():
    check(cal.digest(FILE) == RESULT)
    return report(json.loads(FILE.read_bytes()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    parser.add_argument("--detail", action="store_true")
    args = parser.parse_args()
    summary = verify()
    if args.replay:
        check(encode(replay()) == FILE.read_bytes())
    print(json.dumps(summary if args.detail else summary["feeds"], sort_keys=True))
