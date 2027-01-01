"""Replay public release times online, omitting entire editions on a failed read."""

import hashlib
import json
import sys
from datetime import datetime, timezone

from tools.offerwatch_renew_firstlook_next import queue

from . import catch_renew_firstlook as base

OUT = base.ROOT / "results/catch-renew-firstlook-chain.json"
PIN = "8f7d4f0b05e687a6fa88636f1d97eb6458b37d651024b40218d248323a5053a3"
MODES = (
    "day",
    "week",
    "end",
    "bridge",
    "retry",
    "weekEnd",
    "weekBridge",
    "weekRetry",
    "weekBoth",
    "weekRecover",
    "weekAdaptive",
)


def collect():
    series, _ = base.read("GB", base.source()["GB"])
    result = []
    seen = set()
    for at, live, previews in series:
        starts = {i.start for i in live}
        ends = {i.end for i in live}
        base.check(
            len(starts) == len(ends) == 1 and not any(i.key in seen for i in live)
        )
        seen.update(i.key for i in live)
        result.append(
            [
                at,
                min(starts),
                min(ends),
                len(live),
                sorted([list(s) for s in {(i.start, i.end) for i in previews}]),
            ]
        )
    return result


def calendar(rows, daily):
    # In this fixed sample the regular announcements use 08:00 Pacific.
    date = rows[0][0] // base.DAY * base.DAY + base.DAY
    result = set()
    while date <= rows[-1][0]:
        dst = date < base.millis("2026-11-01")
        if daily or datetime.fromtimestamp(date / 1000, timezone.utc).weekday() == 3:
            result.add(date + (15 if dst else 16) * base.HOUR)
        date += base.DAY
    return result


def run(rows, mode, outage):
    base.check(mode in MODES)
    bridge = mode in ("bridge", "weekBridge", "weekBoth", "weekAdaptive")
    daily = calendar(rows, True)
    recover = False
    retry = mode in ("retry", "weekRetry", "weekBoth")
    dynamic = mode not in ("day", "week")
    recurring = (
        calendar(rows, mode == "day")
        if mode == "day" or mode.startswith("week")
        else set()
    )
    pending = []
    hits = miss = blocked = fail = calls = idle = 0
    for i, (t, start, end, n, events) in enumerate(rows):
        base.check(
            start <= t < end
            and t + base.LAG < end
            and (not i or rows[i - 1][0] < start)
        )
        if i:
            # count all earlier checks without letting them see a future publication
            allowed = recurring.union(pending)
            if recover:
                allowed |= daily
            due = {x for x in allowed if rows[i - 1][0] < x <= t}
            early = {x for x in due if x < start}
            usable = due - early
            idle += len(early)
            calls += len(early) + int(bool(usable))
            if i in outage:
                blocked += n
            if not usable:
                if i not in outage:
                    miss += n
                pending = [x for x in pending if x > t]
                continue
            if i in outage:
                fail += 1
                # Schedule from actual response time, no hidden edition fields.
                pending = queue(
                    {
                        "now_ms": t,
                        "pending_ms": pending,
                        "retry_ms": t + base.DAY if retry else None,
                    }
                )["pending_ms"]
                recover = mode in ("weekRecover", "weekAdaptive") and not pending
                continue
            recover = False
            hits += n
        if dynamic:
            pending = queue(
                {
                    "now_ms": t,
                    "expires_ms": [end],
                    "previews_ms": events if bridge else [],
                }
            )["pending_ms"]
    base.check(hits + blocked + miss == sum(r[3] for r in rows[1:]))
    return {
        "hit": hits,
        "blocked": blocked,
        "extraMiss": miss,
        "calls": calls,
        "failed": fail,
        "idle": idle,
    }


def report(rows):
    by_size = {}
    for size in (0, 1, 2):
        entries = {}
        for mode in MODES:
            events = [
                run(rows, mode, set(range(i, i + size)))
                for i in (range(1, len(rows) - size + 1) if size else [1])
            ]
            entries[mode] = {key: sum(r[key] for r in events) for key in events[0]} | {
                "runs": len(events),
                "worstExtra": max(r["extraMiss"] for r in events),
                "perfect": sum(r["extraMiss"] == 0 for r in events),
            }
        by_size[str(size)] = entries
    return by_size


def frozen():
    raw = OUT.read_bytes()
    base.check(hashlib.sha256(raw).hexdigest() == PIN)
    data = json.loads(raw)
    base.check(report(data["editions"]) == data["stress"])
    return data


if __name__ == "__main__":
    base.check(sys.argv[1:] in ([], ["--raw"]))
    saved = frozen()
    if sys.argv[1:]:
        base.check(saved["editions"] == collect())
    print(json.dumps({k: v["weekBridge"] for k, v in saved["stress"].items()}))
