"""Replay stale candidate filtering over observed prices, with a direct-origin control."""

import argparse
import json
from bisect import bisect_left
from collections import Counter, defaultdict
from itertools import pairwise
from pathlib import Path

from . import catch_ledger_sources as source

ROOT = source.ROOT
FILE = ROOT / "results/measured/catch-beacon-trace.json"
PLAN = ROOT / "research/catch-beacon-trace-plan.ko.md"
PLAN_HASH = "97a819d7b839bc1f13282a76fbf466f657254dfbf566344a51f2fdf576b0fc8e"
DAY = 86400
LAGS = (1, 2, 4)


def check(condition):
    if not condition:
        raise ValueError("Unexpected beacon trace or aggregate")


def inputs():
    check(source.digest(PLAN) == PLAN_HASH)
    files = (
        PLAN,
        Path(__file__),
        source.store_prices.MANIFEST,
        *(
            Path(mod.__file__)
            for mod in (
                source,
                source.ledger_history,
                source.store_prices,
                source.clock,
                source.mx,
            )
        ),
    )
    return {str(f.relative_to(ROOT)): source.digest(f) for f in files}


def revisions(rows):
    """Retain every price version even when its eligibility is unchanged."""
    result = []
    previous = None
    last = -1
    for i, price, regular in rows:
        check(0 < price <= regular and last < i)
        last = i
        if previous != (price, regular):
            result.append((i, 5 * price <= 4 * regular))
        previous = price, regular
    return tuple(result)


def replay(starts, ends, edits, *, sparse=False):
    """An edit records a new price pair. Enrolment anchors the local cache."""
    first = edits[0][0]
    n = len(starts) - first
    check(
        0 <= first < len(starts)
        and edits[-1][0] < len(starts)
        and all(a[0] < b[0] for a, b in pairwise(edits))
    )
    qualifies = [False] * n
    versions = [0] * n
    for v, (j, eligible) in enumerate(edits):
        start = j - first
        stop = edits[v + 1][0] - first if v + 1 < len(edits) else n
        qualifies[start:stop] = [eligible] * (stop - start)
        versions[start:stop] = [v] * (stop - start)
    checks = range(1, n)
    recorded = {i - first for i, _ in edits} if sparse else set(range(n))
    totals = Counter(apps=1, visits=n - 1, observed_visits=len(recorded) - 1)
    windows = []
    dense = set()
    closed = []
    for i in checks:
        if qualifies[i - 1] or not qualifies[i]:
            continue
        end = next((k for k in range(i + 1, n) if not qualifies[k]), n)
        if end < n:
            closed.append(range(i, end))
        deadline = starts[first + i] + DAY
        if deadline > starts[-1]:
            totals["censored"] += 1
            continue
        stop = min(end, bisect_left(ends, deadline) - first)
        check(stop > i)
        windows.append(range(i, stop))
        totals["next_ineligible"] += end == i + 1
        totals["only_opening"] += stop == i + 1
        # Post hoc: separate actual reversals from the lack of a second scan.
        if ends[first + i + 1] < deadline:
            totals["revisit"] += 1
            totals["reversal_within_day"] += end == i + 1
            if ends[first + i] - starts[first + i - 1] < DAY:
                dense.add(i)
    totals.update(
        windows=len(windows),
        closed=len(closed),
        window_apps=int(bool(windows)),
        dense=len(dense),
    )
    strategies = {}

    def score(name, selected):
        # Conditional GET transfers one body per distinct queried revision after enrolment.
        bodies = len({versions[i] for i in selected if versions[i]})
        successes = set()
        metrics = Counter(
            version_checks=0,
            origin_checks=len(selected),
            price_bodies=bodies,
            hits=0,
            opening_hits=0,
            recorded_hits=0,
            within_6h=0,
            within_12h=0,
            only_opening_hits=0,
            closed_hits=0,
        )
        for window in windows:
            when = next((k for k in window if k in selected), None)
            if when is not None:
                successes.add(window.start)
                metrics["hits"] += 1
                metrics["opening_hits"] += when == window.start
                metrics["recorded_hits"] += when in recorded
                # Post hoc time sensitivity uses the same fully followed entrances.
                elapsed = ends[first + when] - starts[first + window.start]
                metrics["within_6h"] += elapsed < 6 * 3600
                metrics["within_12h"] += elapsed < 12 * 3600
                metrics["only_opening_hits"] += len(window) == 1
        metrics["closed_hits"] = sum(
            any(k in selected for k in window) for window in closed
        )
        metrics["dense_hits"] = len(dense & successes)
        strategies[name] = metrics
        return successes

    score("direct", set(checks))
    # Compare with the saved version *before* filtering on price. Unchanged
    # versions cannot begin a new eligibility interval under this test.
    score("beacon", {i for i in checks if versions[i] != versions[i - 1]})
    strategies["beacon"]["version_checks"] = n - 1
    for phase in range(4):
        score(f"periodic{phase}", set(range(phase + 1, n, 4)))
    for lag in LAGS:
        selected = {i for i in checks if qualifies[max(0, i - lag)]}
        name = f"lag{lag}"
        caught = score(name, selected)
        # A beacon delayed exactly like the listing never reports a mismatch.
        strategies[name + "_shared"] = strategies[name].copy()
        strategies[name + "_shared"]["version_checks"] = n - 1
        if lag == 1:
            one = caught
        else:
            strategies[name].update(
                gained_vs_lag1=len(caught - one), lost_vs_lag1=len(one - caught)
            )
        for phase in range(4):
            score(f"{name}_phase{phase}", selected.union(range(phase + 1, n, 4)))
    return totals, strategies


def analyze(starts, ends, histories, *, sparse=False):
    check(
        len(starts) == len(ends)
        and all(a <= b < a + DAY for a, b in zip(starts, ends))
        and all(a < b for a, b in zip(ends, starts[1:]))
    )
    totals = Counter()
    strategies = defaultdict(Counter)
    for edits, count in histories.items():
        t, s = replay(starts, ends, edits, sparse=sparse)
        totals.update({k: v * count for k, v in t.items()})
        for policy, m in s.items():
            strategies[policy].update({k: v * count for k, v in m.items()})
    return {
        "first_utc": source.mx.stamp(starts[0]),
        "last_utc": source.mx.stamp(ends[-1]),
        "snapshots": len(starts),
        "totals": totals,
        "policies": dict(strategies),
    }


def united_states():
    files = source.clock.manifest()
    us = source.store_prices.INDEX["us"]
    panel = defaultdict(list)
    for i, file in enumerate(files):
        for key, (q, r) in source.ledger_history.prices(file).items():
            if key % len(source.store_prices.MARKETS) == us:
                panel[key].append((i, q, r))
    histories = Counter(
        revisions(rows) for rows in panel.values() if len(rows) == len(files)
    )
    return analyze(
        [source.clock.seconds(f["start"]) for f in files],
        [source.clock.seconds(f["end"]) for f in files],
        histories,
    )


def mexico():
    table, counts = source.mx.read_steam(ROOT / "artifacts/catch-ledger-sources-mx.zip")
    times = sorted(counts)
    index = {t: i for i, t in enumerate(times)}
    histories = Counter(
        revisions((index[t], q, r) for t, q, r in rows)
        for rows in table.values()
        if all(q for _, q, _ in rows)
    )
    return analyze(times, times, histories, sparse=True)


def measure():
    return {
        "inputs": inputs(),
        "mx_members_sha256": source.mx.STEAM,
        "us": united_states(),
        "mx": mexico(),
    }


def verify(data):
    check(data["inputs"] == inputs() and data["mx_members_sha256"] == source.mx.STEAM)
    for country, n, count in [("us", 27, 14634), ("mx", 141, 184825)]:
        study = data[country]
        t, p = study["totals"], study["policies"]
        check(study["snapshots"] == n and t["apps"] == count)
        check(all(type(v) is int and v >= 0 for v in t.values()))
        check(0 < t["next_ineligible"] <= t["only_opening"] <= t["windows"])
        check(0 <= t["dense"] <= t["revisit"] <= t["windows"])
        check(
            t["windows"] - t["revisit"] + t["reversal_within_day"] == t["only_opening"]
        )
        for metrics in p.values():
            check(all(type(v) is int and v >= 0 for v in metrics.values()))
            check(
                metrics["opening_hits"]
                <= metrics["recorded_hits"]
                <= metrics["hits"]
                <= t["windows"]
            )
            check(metrics["dense_hits"] <= min(metrics["hits"], t["dense"]))
            check(metrics["within_6h"] <= metrics["within_12h"] <= metrics["hits"])
            check(
                metrics["only_opening_hits"]
                <= min(metrics["opening_hits"], t["only_opening"])
            )
            check(metrics["price_bodies"] <= metrics["origin_checks"] <= t["visits"])
            check(metrics["closed_hits"] <= t["closed"])
            if country == "us":
                check(metrics["recorded_hits"] == metrics["hits"])
        check(p["direct"]["hits"] == p["beacon"]["hits"] == t["windows"])
        check(p["direct"]["closed_hits"] == p["beacon"]["closed_hits"] == t["closed"])
        check(
            p["direct"]["opening_hits"] == p["beacon"]["opening_hits"] == t["windows"]
        )
        check(
            p["direct"]["origin_checks"] == p["beacon"]["version_checks"] == t["visits"]
        )
        check(
            p["direct"]["price_bodies"]
            == p["beacon"]["price_bodies"]
            == p["beacon"]["origin_checks"]
        )
        check(p["lag1"]["hits"] == t["windows"] - t["only_opening"])
        for lag in LAGS:
            name = f"lag{lag}"
            common = {k: v for k, v in p[name].items() if not k.endswith("_vs_lag1")}
            check(p[name + "_shared"] == dict(common, version_checks=t["visits"]))
            if lag > 1:
                check(
                    p[name]["hits"]
                    == p["lag1"]["hits"]
                    + p[name]["gained_vs_lag1"]
                    - p[name]["lost_vs_lag1"]
                )
            for phase in range(4):
                supplemented = p[f"{name}_phase{phase}"]
                check(p[f"periodic{phase}"]["hits"] <= supplemented["hits"])
                check(p[name]["hits"] <= supplemented["hits"] <= t["windows"])
                check(
                    p[name]["origin_checks"]
                    <= supplemented["origin_checks"]
                    <= t["visits"]
                )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--measure", action="store_true")
    group.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    data = measure() if args.measure or args.replay else json.loads(FILE.read_text())
    verify(data)
    raw = json.dumps(data, sort_keys=True, indent=2) + "\n"
    if args.measure:
        FILE.write_text(raw)
    else:
        check(FILE.read_text() == raw)
    print("Beacon trace verified")


if __name__ == "__main__":
    main()
