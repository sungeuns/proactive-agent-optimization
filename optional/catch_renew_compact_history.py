"""Check the Switchboard Compact adoption replay. Aggregate evidence only."""

import argparse
from hashlib import sha256
from pathlib import Path
from zlib import ZLIB_RUNTIME_VERSION

from . import catch_renew_compact_history_replay as replay
from . import catch_renew_switchboard_history as base
from .catch_renew_watchlist_history import need, prior

PLAN = base.PLAN.with_name("catch-renew-compact-history-plan.ko.md")
PLAN_PIN = "ee73051405f7f1aa2bfeb93ea26ef15f8c787c79a662c2bec9746108b6faa13c"
OUT = base.OUT.with_name("catch-renew-compact-history.json")
PIN = "6f791fa0fc6c4f5fb02335602d8f2ab23a1bdc7e578d74a17b440b9b6abe450f"
CODEC = Path(replay.codec.__file__)
CODEC_PIN = "f0f66add3bea9e9f5a24bd7b6bca032ff33c632342ef172439ddd81b322a0427"
DENSE = (1, 10, 50, 100, 300, 1000)


def percentile(histo, pct):
    count = sum(histo.values())
    need(count > 0 and 1 <= pct <= 100)
    target = (count * pct + 99) // 100
    for k in sorted(histo, key=int):
        target -= histo[k]
        if target <= 0:
            return int(k)
    raise ValueError("missing percentile")


def describe(histogram):
    return {str(p): percentile(histogram, p) for p in (50, 90, 95, 99, 100)}


def bill(row, n, mode):
    """Same frame schedule, aligned reconnects, one direct fallback per listener."""
    x = row["observations"]
    frames = x["frames"]
    raw = row["raw_" + mode]
    joins = row["sessions"][mode]
    fallback = x.get(mode + "Fallback", 0)
    need(n >= 1)
    local = raw["previous"] + (500 - 8) * frames
    common = fallback + joins * 500 + x["beats25"] * 13
    total = {k: local + n * (common + payload) for k, payload in raw.items()}
    return {"sharedOriginBytes": local, "perClientOther": common, "totalBytes": total}


def first_clients(row, mode, gain):
    """First supported size meeting a payload goal after shared and per-client cost."""
    need(type(gain) is int and gain > 1)
    for count in range(1, 257):
        costs = bill(row, count, mode)["totalBytes"]
        if costs["compact"] * gain <= costs["previous"]:
            return count
    return None


def stress_pages(width, edits, frames=60):
    # Move the changed slice around the list so resets span the entire SKU range.
    items = {i: replay.fake(i, 0) for i in range(1, width + 1)}
    for i in range(frames):
        if i:
            items = items.copy()
            for j in range(edits):
                pid = ((i - 1) * edits + j) % width + 1
                items[pid] = replay.fake(pid, 0, i)
        yield replay.api.Page(replay.EPOCH + i, items, None, False)


def variations(n):
    return sorted({0, 1, n // 10, n})


def stress():
    result = {}
    for n in DENSE:
        result[str(n)] = {}
        for k in variations(n):
            row = replay.measure(stress_pages(n, k), replay.EPOCH, 0)
            need(row["observations"]["insertsOrChanges"] == 59 * k)
            result[str(n)][str(k)] = {
                key: row[key] for key in ("raw_steady", "gzip_steady", "singleGzip")
            }
    return result


def compare(row):
    return {
        "rowsPerFrame": describe(row["histogram"]),
        "editsPerTransition": describe(row["edits"]),
        "bills": {
            str(n): {mode: bill(row, n, mode) for mode in replay.CADENCE}
            for n in (1, 10, 100)
        },
    }


def package(markets, changes, reference, version):
    return {
        "credit": reference["credit"],
        "files": reference["files"],
        "inputs": reference["inputs"],
        "plan": PLAN_PIN,
        "codec": CODEC_PIN,
        "prior": base.PIN,
        "zlib": version,
        "markets": markets,
        "stress": changes,
        "comparison": {
            name: {part: compare(row) for part, row in by_part.items()}
            for name, by_part in markets.items()
        },
    }


def verify(row, prior_row):
    totals = row["observations"]
    obs = totals["frames"]
    sizes = row["histogram"]
    edits = row["edits"]
    sessions = row["sessions"]
    need(obs == prior_row["live"] and totals["rows"] == prior_row["rowslive"])
    need(totals["beats25"] == prior_row["beats25"])
    need(sum(sizes.values()) == obs and sum(edits.values()) == obs - prior_row["shops"])
    need(sum(int(k) * n for k, n in sizes.items()) == totals["rows"])
    need(
        sum(int(k) * n for k, n in edits.items())
        == totals["insertsOrChanges"] + totals["removals"]
    )
    need(0 <= totals["delta"] <= obs - sizes.get("0", 0))
    need(0 <= totals.get("sameNonempty", 0) <= edits.get("0", 0))
    need(0 <= totals.get("sameNonempty", 0) <= totals["delta"])
    need(
        sessions["steady"]
        == prior_row["shops"]
        <= sessions["hourly"]
        <= sessions["tenMinutes"]
        <= obs
    )
    for mode in replay.CADENCE:
        raw = row["raw_" + mode]
        need(raw["compact"] <= raw["array"] < raw["previous"])
        need(raw["compact"] >= row["raw_steady"]["compact"])
        need(raw["previous"] == row["raw_steady"]["previous"])
        need(raw["array"] == row["raw_steady"]["array"])
        for field in ("raw_" + mode, "gzip_" + mode, "singleGzip"):
            need(set(row[field]) == set(replay.LANES))
            need(all(type(x) is int and x > 0 for x in row[field].values()))
        need(
            totals.get(mode + "Fallback", 0)
            >= 500 * (sessions[mode] - sessions["steady"])
        )


def check():
    need(sha256(PLAN.read_bytes()).hexdigest() == PLAN_PIN)
    need(sha256(CODEC.read_bytes()).hexdigest() == CODEC_PIN)
    baseline = base.check()
    doc = prior.load(OUT, PIN)
    need(doc == package(doc["markets"], doc["stress"], baseline, doc["zlib"]))
    need(doc["markets"].keys() == baseline["markets"].keys())
    for name, entries in doc["markets"].items():
        need(set(entries) == {"load", "peak"})
        for part, row in entries.items():
            verify(row, baseline["markets"][name][part])
    for n in DENSE:
        cases = doc["stress"][str(n)]
        need(set(cases) == set(map(str, variations(n))))
        for edits, terms in cases.items():
            raw = terms["raw_steady"]
            need(raw["compact"] <= raw["array"] < raw["previous"])
            if int(edits) == n:
                need(raw["compact"] == raw["array"])
    return doc


def uncompressed(value):
    if not isinstance(value, dict):
        return value
    return {
        k: uncompressed(v)
        for k, v in value.items()
        if not k.startswith("gzip_") and k not in ("zlib", "singleGzip")
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw", type=Path, metavar="REES46_DIR")
    parser.add_argument("--workers", type=int, default=4, choices=range(1, 13))
    args = parser.parse_args()
    doc = check()
    if args.raw:
        markets, files = base.read(args.raw)
        need(files == doc["files"])
        result = package(
            replay.simulate(markets, args.workers),
            stress(),
            base.check(),
            ZLIB_RUNTIME_VERSION,
        )
        if ZLIB_RUNTIME_VERSION == doc["zlib"]:
            need(result == doc)
        else:
            need(uncompressed(result) == uncompressed(doc))
            print("Different zlib version. Verified plain sizes only.")
    for m, parts in doc["markets"].items():
        for part, row in parts.items():
            print(
                m,
                part,
                "active rows p50/90/95/99/max",
                *describe(row["histogram"]).values(),
            )
            for name in ("raw_steady", "gzip_steady", "singleGzip"):
                print(name, *(row[name][k] for k in replay.LANES))
            for cadence in replay.CADENCE:
                print(
                    cadence,
                    "first modeled group for 2x and 10x",
                    *(first_clients(row, cadence, k) for k in (2, 10)),
                )


if __name__ == "__main__":
    main()
