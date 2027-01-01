"""Post hoc, deterministic replay of late confirmation deadlines. No network I/O."""

import json
import sys
from pathlib import Path

from . import catch_renew_gather as g
from .catch_renew_gather import MS, check, digest, same

OUT = g.OUT.with_name("catch-renew-gather-delay.json")
DELAYS = (0, 20, 50, 100, 250, 400, 500, 600, None)
RTTS = (0, 10, 20, 30, 40, 50, 75, 100, 150, 250, 400, 500, 600)
METHODS = ("early", "patch", "earlyPatch")
ARRIVAL = 910 * MS
DEADLINE = 1000 * MS


def trace(row, result, mode):
    method = row["method"]
    start = row["sale"]["base"] * 1000 * MS
    notice = row["change"][1]
    pick, keys = row["batches"][1]
    q = row["calls"][1]
    early = method == "early"
    base = pick if early else q["end"]
    gap = q["start"] - (notice if early else pick)
    offsets = []
    prev = base
    for key in keys:
        a, b, good, _ = row["decisions"][key]
        check(prev <= a <= b < start + DEADLINE, "censored late decision")
        prev = b
        same(good, key in result["confirmed"], "late verification")
        offsets.append([b - base, good])
    count = result["counts"]
    same(len(keys), 32, "late group")
    same(sum(ok for _, ok in offsets), count["secondTargets"], "late targets")
    same(count["second"], count["secondTargets"], "incomplete calibration")
    check(gap >= 0 and start + ARRIVAL <= pick and notice <= pick, "timing")
    if early:
        check(q["end"] <= pick, "early completion")
    return {
        "mode": mode,
        "scene": row["scene"],
        "format": row["format"],
        "keys": keys,
        "notice": notice - start,
        "pick": pick - start,
        "gap": gap,
        "query": q["end"] - q["start"],
        "offsets": offsets,
        "items": count["items"],
        "queries": count["queries"],
    }


def load():
    rows = {k: [] for k in ("early", "patch")}
    for i, mode in enumerate(g.PINS):
        shop = g.load(mode)
        cases = g.audit(shop, bool(i))["cases"]
        for row in shop["trials"]:
            method = row["method"]
            if method not in rows or row["scene"] not in ("add", "remove"):
                continue
            key = "-".join((row["scene"], row["format"], method))
            rows[method].append(trace(row, cases[key], mode))
    for records in rows.values():
        same(len(records), 8, "sample")
        same(sum(ok for r in records for _, ok in r["offsets"]), 248, "denominator")
    return rows


def score(records, early, delay, rtt):
    """Wait for positive evidence, then gate the entire late batch on its refresh."""
    if delay is None:
        return 0
    total = 0
    for r in records:
        informed = r["notice"] + delay * MS
        launch = informed if early else max(informed, r["pick"])
        ready = max(r["pick"], launch + r["gap"] + r["query"] + rtt * MS)
        total += sum(good and ready + t < DEADLINE for t, good in r["offsets"])
    return total


def grid(rows, method):
    records = rows["early" if method == "early" else "patch"]
    return [[score(records, method != "patch", d, r) for r in RTTS] for d in DELAYS]


def limit(rows, method):
    """Maximum integer added milliseconds preserving every eligible decision at delay=0."""
    records = rows["early" if method == "early" else "patch"]
    early = method != "patch"
    ns = min(
        DEADLINE
        - (r["notice"] if early else r["pick"])
        - r["gap"]
        - r["query"]
        - max(t for t, good in r["offsets"] if good)
        for r in records
    )
    bound = (ns - 1) // MS
    same(score(records, early, 0, bound), 248, "all confirmed at bound")
    check(score(records, early, 0, bound + 1) < 248, "upper bound")
    return bound


def compute():
    rows = load()
    tables = {m: grid(rows, m) for m in METHODS}
    for table in tables.values():
        same(table[0][0], 248, "baseline")
    return {
        "kind": "post-hoc-confirmation-replay",
        "captures": g.PINS,
        "sources": {
            p.name: digest(p.read_bytes()) for p in (Path(__file__), Path(g.__file__))
        },
        "targets": 248,
        "allConfirmedMaxExtraRttMsAtZeroDelay": {m: limit(rows, m) for m in METHODS},
        "noticeDelayMs": DELAYS,
        "extraRefreshRttMs": RTTS,
        "requestTracesNs": rows,
        "confirmed": tables,
    }


def main():
    data = compute()
    if sys.argv[1:] == ["--write"]:
        with OUT.open("x") as f:
            json.dump(data, f, sort_keys=True, separators=(",", ":"))
    same(json.loads(OUT.read_bytes()), data, "delay replay")
    print("additional round trip ms", *RTTS)
    for name, table in data["confirmed"].items():
        for d, scores in zip(DELAYS, table, strict=True):
            print(name, d, *scores)


if __name__ == "__main__":
    main()
