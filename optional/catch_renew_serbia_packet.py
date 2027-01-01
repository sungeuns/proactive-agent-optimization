"""Replay the public merchant CSV to private calendar check on four Serbian archives."""

import hashlib
import json
import sys
import zlib
from collections import Counter, defaultdict

from tools import offerwatch_renew_calendar as transport

from . import catch_renew_serbia as lab

FILE = lab.FILE.with_name("catch-renew-serbia-packet.json")
PIN = "478a34c1ce406f46646a5dcec43313d0f9f72e12f4394770ff66c72e74f5eb6e"
check = lab.check
MAIN = tuple(lab.CHAINS)
ZERO = ("univerexport_zero",)


def ordinal(path):
    prices = sorted({n for pair in path for n in pair})
    return tuple(tuple(prices.index(n) + 1 for n in pair) for pair in path)


def panels():
    for name, info in lab.sources().items():
        file = lab.RAW / (name + ".csv")
        check(lab.digest(file) == info["sha256"])
        for zero in [False, True] if name == "univerexport" else [False]:
            grids, _ = lab.read(file, zero)
            yield name + ("_zero" if zero else ""), grids


def collect():
    masked = {}
    exact = {}
    for label, grids in panels():
        masked[label] = {}
        exact[label] = {}
        for window, (a, b) in lab.WINDOWS.items():
            tabs = grids[a : b + 1]
            groups = defaultdict(list)
            for key, r in tabs[0].items():
                if r is None or r.end is None or not all(t.get(key) for t in tabs):
                    continue
                groups[key[1]].append(
                    tuple((t[key].regular, t[key].unit) for t in tabs)
                )
            ordered = [sorted(rows, key=ordinal) for _, rows in sorted(groups.items())]
            masked[label][window] = [
                sorted([path, n] for path, n in Counter(map(ordinal, rows)).items())
                for rows in ordered
            ]
            exact[label][window] = ordered
    return masked, exact


def recreate(masked):
    return {
        label: {
            name: [[path for path, n in block for _ in range(n)] for block in blocks]
            for name, blocks in windows.items()
        }
        for label, windows in masked.items()
    }


def canonical(paths, times):
    lines = ["sku,from_ms,to_ms,regular,unit"]
    for i, (left, right) in enumerate(times):
        for sku, path in paths.items():
            reg, unit = path[i]
            lines.append(f"{sku},{left},{right},{reg},{unit}")
    return ("\n".join(lines) + "\n").encode("ascii")


def reference(path, times, cutoff):
    regular, unit = path[-1]
    if unit >= regular:
        return False
    observed = None
    for i, (price, actual) in enumerate(path[:-1]):
        if times[i][0] > cutoff and price == actual:
            observed = price
    return observed is not None and observed > unit


def gzip_size(data):
    compressor = zlib.compressobj(6, wbits=31)
    return len(compressor.compress(data) + compressor.flush())


def measure(batch, times, stats, volume, wire=None):
    rows = {f"P{i:03d}": row for i, row in enumerate(batch)}
    raw = canonical(rows, times)
    packet = transport.pack(raw)
    volume.update(batches=1, csv=len(raw), packet=len(packet))
    if wire is not None:
        rectangular = lab.encode([times, [[sku, *path] for sku, path in rows.items()]])
        wire.update(
            csv=gzip_size(raw),
            packet=gzip_size(packet),
            matrix=gzip_size(rectangular),
            matrix_raw=len(rectangular),
        )
    stats.update(
        complete=len(rows), stable=sum(len({a for a, _ in p}) == 1 for p in batch)
    )
    # The same anonymous public payload serves every cutoff.
    for j, (when, _) in enumerate(times[:-1]):
        expected = sorted(
            sku for sku, path in rows.items() if reference(path, times, when)
        )
        actual = transport.inspect(packet, when, times[-1][0])
        check(actual == {"products": len(rows), "status": "replay", "check": expected})
        stats["checked"] += len(batch)
        stats[f"found{j}"] += len(expected)
        if j == 0:
            for sku in expected:
                path = rows[sku]
                same = path[0][1] == path[-1][1]
                stable = len({a for a, _ in path}) == 1
                stats.update(
                    same=int(same),
                    stable_hit=int(stable),
                    stable_same=int(same and stable),
                )


def run(data, wire=None):
    stats = {}
    volume = {}
    for key, labels in (("strict", MAIN), ("zero_only", ZERO)):
        stats[key] = {}
        volume[key] = {}
        for window, (a, b) in lab.WINDOWS.items():
            times = [
                (
                    int(lab.midnight(d).timestamp()) * 1000,
                    int(lab.midnight(d).timestamp()) * 1000 + 1,
                )
                for d in lab.DATES[a : b + 1]
            ]
            stats[key][window] = s = Counter()
            volume[key][window] = v = Counter()
            for label in labels:
                for rows in data[label][window]:
                    for pos in range(0, len(rows), 100):
                        measure(
                            rows[pos : pos + 100],
                            times,
                            s,
                            v,
                            wire if key == "strict" and window == "main" else None,
                        )
    return {"stats": stats, "bytes": volume}


def build(wire=None):
    masked, exact = collect()
    original = run(exact, wire)
    check(run(recreate(masked))["stats"] == original["stats"])
    return {"source": lab.digest(lab.FILE), "ordinal_groups": masked, **original}


def verify(doc):
    check(doc["source"] == lab.digest(lab.FILE))
    prior = json.loads(lab.FILE.read_bytes())
    lab.verify(prior)
    check(hashlib.sha256(lab.encode(doc)).hexdigest() == PIN)
    check(run(recreate(doc["ordinal_groups"]))["stats"] == doc["stats"])
    for key, labels in (("strict", MAIN), ("zero_only", ZERO)):
        for name, (a, b) in lab.WINDOWS.items():
            all_rows = [
                pair
                for label in labels
                for pair in prior["evidence"][label]["samples"][name]["groups"]
            ]
            all_stats = lab.score(all_rows, b - a - 1, "all")["total"]
            stable = lab.score(all_rows, b - a - 1, "stable")["total"]
            s = doc["stats"][key][name]
            check(
                (s["complete"], s["found0"], s["same"])
                == (all_stats["enrolled"], all_stats["truth"], all_stats["equal"])
            )
            check(
                (s["stable"], s["stable_hit"], s["stable_same"])
                == (stable["enrolled"], stable["truth"], stable["equal"])
            )
            check(
                s["checked"] == (b - a) * s["complete"] and s[f"found{b - a - 1}"] == 0
            )
    return doc["stats"]["strict"]["main"]


if __name__ == "__main__":
    check(sys.argv[1:] in ([], ["--replay"]))
    doc = json.loads(FILE.read_bytes())
    print(verify(doc))
    if sys.argv[1:]:
        wire = Counter()
        check(lab.encode(build(wire)) == lab.encode(doc))
        print("gzip sensitivity", zlib.ZLIB_RUNTIME_VERSION, dict(wire))
