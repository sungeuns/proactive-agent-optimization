"""Local replay of public sale end changes for holders of the same prior roster."""

import argparse
import gzip
import hashlib
import json
from itertools import groupby
from pathlib import Path

DEMO = Path(__file__).resolve().parents[1] / "examples/window/store.json"
MODES = ("all", "changed", "gaps", "positions", "vector", "runs")


def require(condition):
    if not condition:
        raise ValueError("Unusable sale roster or update. Reload the public source.")


def encode(data):
    return json.dumps(data, separators=(",", ":"), allow_nan=False).encode("ascii")


def size(data):
    return len(gzip.compress(encode(data), compresslevel=6, mtime=0))


def checksum(base, name, body):
    # Detect mismatched cache entries and accidental truncation. Not authentication.
    return hashlib.sha256(encode([base, name, body])).hexdigest()


def identity(branch, before, today, roster):
    """Roster = sorted (public numeric id, first day, last day, public terms digest)."""
    require(type(branch) is str and 1 <= len(branch) <= 64 and branch.isascii())
    require(
        type(before) is int and type(today) is int and 0 < before < today <= 3652059
    )
    last = -1
    for key, start, end, terms in roster:
        require(all(type(i) is int for i in (key, start, end)))
        require(last < key < 2**53 and 0 < start <= before and today < end <= 3652059)
        require(type(terms) is str and terms and terms.isascii())
        last = key
    return hashlib.sha256(encode([branch, before, today, roster])).hexdigest()


def variants(branch, before, today, roster, dates):
    """None means stop and revalidate. Zero in a vector means an unchanged day."""
    digest = identity(branch, before, today, roster)
    require(len(roster) == len(dates))
    full, changed, gaps, positions, vector = [], [], [], [], []
    previous = -1
    for i, ((key, start, old, _), end) in enumerate(zip(roster, dates, strict=True)):
        require(end is None or (type(end) is int and start < end <= 3652059))
        full.append([key, None if end is None else end - today])
        diff = None if end is None else end - old
        vector.append(diff)
        if diff != 0:
            changed.append([key, diff])
            gaps.append([key - previous, diff])
            previous = key
            positions.append([i, diff])
    runs = [[sum(1 for _ in group), value] for value, group in groupby(vector)]
    return {
        name: [checksum(digest, name, body), today, name, body]
        for name, body in zip(
            MODES, (full, changed, gaps, positions, vector, runs), strict=True
        )
    }


def apply(branch, before, today, roster, packet):
    """Trusted complete seller messages only. Recompute the baseline before indexing."""
    require(type(packet) is list and len(packet) == 4)
    digest, target, mode, body = packet
    require(type(target) is int and target == today)
    n = len(roster)
    require(mode in MODES and type(body) is list and len(body) <= n)
    require(digest == checksum(identity(branch, before, today, roster), mode, body))
    if mode == "vector":
        delta = body
    elif mode == "runs":
        delta = []
        for row in body:
            require(type(row) is list and len(row) == 2)
            count, value = row
            require(type(count) is int and 1 <= count <= n - len(delta))
            delta.extend([value] * count)
    else:
        by_id = {r[0]: i for i, r in enumerate(roster)}
        delta = [0] * n
        last = -1
        previous = -1
        for row in body:
            require(type(row) is list and len(row) == 2)
            key, diff = row
            require(type(key) is int and (diff is None or type(diff) is int))
            if mode == "gaps":
                key += previous
                previous = key
            i = key if mode == "positions" else by_id.get(key, -1)
            require(last < i < n)
            last = i
            if mode == "all" and diff is not None:
                diff += today - roster[i][2]
            delta[i] = diff
        require(mode != "all" or len(body) == n)
    require(len(delta) == n)
    result = []
    for entry, diff in zip(roster, delta, strict=True):
        require(
            diff is None
            or (type(diff) is int and entry[1] < entry[2] + diff <= 3652059)
        )
        result.append(None if diff is None else entry[2] + diff)
    return result


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--lead-days", type=int, default=7)
    args = cli.parse_args()
    require(0 <= args.lead_days < 365)
    e = json.loads(DEMO.read_bytes())
    baseline = e["branch"], e["before"], e["today"], e["roster"]
    options = variants(*baseline, e["dates"])
    best = min(options.values(), key=size)
    current = apply(*baseline, json.loads(encode(best)))
    limit = e["today"] + args.lead_days
    states = []
    for row, day in zip(e["roster"], current, strict=True):
        state = (
            "verify"
            if day is None
            else (
                "gained"
                if row[2] <= limit < day
                else "lost"
                if day <= limit < row[2]
                else "same"
            )
        )
        states.append([row[0], state])
    print(json.dumps({"encoding": best[2], "gzip": size(best), "day_checks": states}))


if __name__ == "__main__":
    main()
