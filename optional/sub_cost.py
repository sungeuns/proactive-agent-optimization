"""Replay a pinned public price archive with synthetic WebSub subscribers; no network."""

import argparse
import json
import random
from bisect import bisect_right
from collections import Counter, defaultdict
from pathlib import Path

from .resend_history import REV, STEAM, check, read_steam, stamp

DAY = 86400
END = 35 * DAY
BREAK = 14 * DAY
SIZES = (1, 8, 64, 512, 4096, 16384, 65536)
ARCH = ("direct", "item", "bucket", "store")
ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/sub-cost.json"
SEED = 44027


def records(archive):
    data, ticks = read_steam(archive)
    start = min(ticks) + 7 * DAY
    check(start + END <= max(ticks))
    series = {}
    for code, history in data.items():
        baseline = next((a for t, a, _ in reversed(history) if t <= start), None)
        if baseline:
            series[int(code)] = [(0, baseline)] + [
                (t - start, a) for t, a, _ in history if start < t < start + END
            ]
    return series, {
        "commit": REV,
        "digest": STEAM,
        "input": sum(ticks.values()),
        "start": stamp(start),
        "end": stamp(start + END),
    }


def index(series):
    buckets = Counter()
    events = defaultdict(Counter)
    for product, observed in series.items():
        b = product % 256
        buckets[b] += 1
        for t, _ in observed[1:]:
            events[t][b] += 1
    return buckets, dict(sorted(events.items()))


def batches(idx, series, watch, arch):
    """Rows of time, callbacks, entries per full body, changed entries, relevant entries."""
    buckets, events = idx
    interest = defaultdict(Counter)
    selected = {sku % 256 for sku in watch}
    for sku in watch:
        for t, _ in series[sku][1:]:
            interest[t][sku % 256] += 1
    rows = []
    for t, changed in events.items():
        matches = interest[t]
        useful = sum(matches.values())
        if arch in ("direct", "item"):
            if useful:
                rows.append((t, useful, 1, 1, 1))
        elif arch == "store":
            rows.append((t, 1, len(series), sum(changed.values()), useful))
        else:
            check(arch == "bucket")
            for b, count in changed.items():
                if b in selected:
                    rows.append((t, 1, buckets[b], count, matches[b]))
    return rows, {
        "store": (1, len(series)),
        "bucket": (len(selected), sum(buckets[b] for b in selected)),
        "direct": (len(watch), len(watch)),
        "item": (len(watch), len(watch)),
    }[arch]


def schedule(lease_days=10, policy="online", pause_days=11):
    lease = DAY * lease_days
    renewal = lease * 4 // 5
    resume = BREAK + pause_days * DAY
    check(
        policy in ("online", "retain", "detach", "return", "ignore")
        and lease_days >= 1
        and BREAK < resume < END
    )
    if policy in ("online", "retain"):
        return len(range(0, END, renewal)), 1, 0, END, END, END
    prior = range(0, BREAK, renewal)
    expires = prior[-1] + lease
    if policy == "detach":
        return len(prior) + len(range(resume, END, renewal)), 2, 0, BREAK, resume, BREAK
    if policy == "ignore":
        check(resume >= expires)
        return len(prior), 0, 0, expires, END, BREAK
    # If still valid, explicitly reconcile at return and use the existing renewal calendar.
    if resume < expires and resume <= prior[-1] + renewal:
        return len(range(0, END, renewal)), 1, 1, resume, resume, BREAK
    return (
        len(prior) + len(range(resume, END, renewal)),
        1,
        0,
        min(expires, resume),
        resume,
        BREAK,
    )


def cost(batch, arch, copies=1, lease=10, policy="online", pause=11):
    rows, (topics, catalog) = batch
    factor = copies if arch == "direct" else 1
    regs, stops, refresh, expires, resume, offline = schedule(lease, policy, pause)
    controls = topics * factor * (regs * 3 + stops * 2 + refresh)
    discovery = catalog * factor * (regs + refresh)
    calls = failed = excess = irrelevant = entries = full = matched = forward = (
        slow_delta
    ) = slow_full = 0
    for t, n, size, changes, hits in rows:
        if expires <= t < resume:
            continue
        failure = offline <= t < expires
        attempts = 1 + int(failure and t + 300 < expires)
        count = n * factor * attempts
        calls += count
        failed += count * failure
        excess += count * (hits == 0)
        irrelevant += count * (changes - hits)
        entries += count * changes
        full += count * size
        if not failure:
            watches = n * hits * copies
            matched += watches
            if policy != "retain" or not BREAK <= t < BREAK + pause * DAY:
                forward += watches
            slow_delta += watches * (
                50 + 1000 * (1024 + 256 * changes) / 1048576 > 1000
            )
            slow_full += watches * (50 + 1000 * (1024 + 256 * size) / 1048576 > 1000)
    requests = controls + calls
    return {
        "subscriptions": topics * factor,
        "catalog": catalog,
        "registrations": topics * factor * regs,
        "controls": controls,
        "callbacks": calls,
        "failed": failed,
        "requests": requests,
        "no_match": excess,
        "irrelevant_changes": irrelevant,
        "changed_rows": entries,
        "initial_and_refresh_rows": discovery,
        "full_rows": full,
        "delta_bytes": 1024 * requests + 256 * (discovery + entries),
        "full_bytes": 1024 * requests + 256 * (discovery + full),
        "matching_watch_events": matched,
        "local_routes": forward if arch != "direct" else 0,
        "slow_delta": slow_delta,
        "slow_full": slow_full,
    }


def alternatives(stats):
    # Continuous operation only. Each fresh registration still retrieves a snapshot.
    delta = stats["delta_bytes"]
    rows = max(stats["catalog"], stats["subscriptions"])
    return {
        "head_renewal_bytes": delta - 256 * (stats["initial_and_refresh_rows"] - rows),
        "one_change_bytes": delta + 1024 * (stats["changed_rows"] - stats["callbacks"]),
        "routed_bytes": delta + 1280 * stats["local_routes"],
        "routed_requests": stats["requests"] + stats["local_routes"],
    }


def crossing(series, store):
    # Incrementally charge each new product without re-evaluating its predecessors.
    # There may be no crossing, even with the entire catalog watched.
    regs, stops, *_ = schedule()
    fixed = (3 * regs + 2 * stops) * 1024
    result = {"1": [], "8": []}
    for seed in range(SEED, SEED + 5):
        ids = sorted(series)
        random.Random(seed).shuffle(ids)
        total = head = 0
        standard = []
        light = []
        for key in ids:
            callbacks = len(series[key]) - 1
            total += fixed + 256 * regs + 1280 * callbacks
            head += fixed + 256 + 1280 * callbacks
            standard.append(total)
            light.append(head)
        for copies in (1, 8):
            entry = {}
            for name in (
                "delta_bytes",
                "full_bytes",
                "head_renewal_bytes",
                "one_change_bytes",
            ):
                curve = light if name == "head_renewal_bytes" else standard
                i = bisect_right(curve, store[name] // copies)
                entry[name] = i + 1 if i < len(ids) else None
            result[str(copies)].append(entry)
    return result


def opportunities(series, watch, pause_days):
    resume = BREAK + pause_days * DAY
    stats = Counter()
    delays = []
    for sku in watch:
        observations = series[sku]
        anchor = observations[0][1]
        opened = None
        for t, p in observations[1:] + [(END, 0)]:
            valid = 0 < p * 100 <= anchor * 95
            if valid and opened is None:
                opened = t
            if opened is not None and not valid:
                stats["total"] += 1
                if BREAK <= opened < resume:
                    stats["paused"] += 1
                    if t <= resume:
                        stats["ended"] += 1
                    else:
                        stats["recoverable"] += 1
                        delays.append(resume - opened)
                        stats["no_later_update"] += int(
                            not any(resume <= tick < t for tick, _ in observations)
                        )
                if opened >= resume:
                    stats["later"] += 1
                opened = None
    return {
        k: stats[k]
        for k in ("total", "paused", "ended", "recoverable", "no_later_update", "later")
    } | {
        "max_delay_seconds": max(delays, default=0),
        "mean_delay_seconds": round(sum(delays) / len(delays)) if delays else 0,
    }


def run(archive):
    series, metadata = records(archive)
    idx = index(series)
    ticks = idx[1]
    check(len(series) >= max(SIZES))
    # No retry straddles a return point in this fixed panel.
    check(
        all(
            not any(x - 300 <= t <= x for t in ticks)
            for x in (BREAK + DAY, BREAK + 11 * DAY)
        )
    )
    items = sorted(series)
    random.Random(SEED).shuffle(items)
    summary = {
        "source": metadata,
        "catalog": len(items),
        "ticks": len(ticks),
        "events": sum(sum(g.values()) for g in ticks.values()),
        "groups": [],
    }
    for width in SIZES:
        watched = items[:width]
        available = {k: batches(idx, series, watched, k) for k in ARCH}
        for copies in (1, 8):
            rows = {k: cost(b, k, copies) for k, b in available.items()}
            for stats in rows.values():
                stats.update(alternatives(stats))
            expected = sum(len(series[s]) - 1 for s in watched) * copies
            check(all(r["matching_watch_events"] == expected for r in rows.values()))
            summary["groups"].append({"distinct": width, "copies": copies, "by": rows})
        if width == 4096:
            summary["leases"] = {
                str(lease): {k: cost(b, k, lease=lease) for k, b in available.items()}
                for lease in (1, 10, 31)
            }
            summary["pause"] = {}
            for days in (1, 11):
                policies = ["detach", "return", "retain"] + (
                    ["ignore"] if days == 11 else []
                )
                summary["pause"][str(days)] = {
                    "opportunities": opportunities(series, watched, days),
                    "policies": {
                        key: {
                            k: cost(available[k], k, policy=key, pause=days)
                            for k in ("direct", "store")
                        }
                        for key in policies
                    },
                }
    summary["crossing"] = crossing(series, summary["groups"][0]["by"]["store"])
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    output = json.dumps(run(args.archive), sort_keys=True, indent=2) + "\n"
    if args.save:
        with OUT.open("x") as f:
            f.write(output)
    else:
        check(OUT.read_text() == output)
    print(OUT.name)
