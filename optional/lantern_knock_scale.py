"""Offline discrete-event replay of revision-only notices, shared reads and cart queues."""

import argparse
import json
from collections import Counter, defaultdict, deque
from dataclasses import asdict, dataclass
from hashlib import sha256
from heapq import heappop, heappush
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "results/lantern-knock-scale.json"
PLAN = ROOT / "research/lantern-knock-scale-plan.ko.md"
DAY = 86400
HOUR = 3600
WATCHERS = 8
BURST = 21605


@dataclass(frozen=True)
class Case:
    n: int = 128
    burst: bool = False
    eligible: int = 1
    duration: int = 15
    noise: int = 0
    sku_rate: int = 8
    cart_rate: int = 16
    lead: int = 5
    offset: int = 0


@dataclass(frozen=True)
class Policy:
    period: int = 0
    hold: bool = False
    push: bool = False
    copies: int = 1
    loss: str = ""
    priority: bool = True
    batch_read: int = 1
    batch_push: int = 1
    first_only: bool = False
    start: bool = False
    lag: int = 0


POLICIES = {
    "timer": Policy(),
    "list16": Policy(16),
    "list60": Policy(60),
    "list300": Policy(300),
    "held": Policy(hold=True),
    "push": Policy(push=True),
    "two": Policy(push=True, batch_read=2),
    "eight": Policy(push=True, batch_read=8),
    "packet": Policy(push=True, batch_push=64),
    "bound": Policy(push=True, first_only=True),
    "start": Policy(push=True, start=True),
    "start_loss": Policy(push=True, start=True, loss="quarter"),
    "start_late": Policy(push=True, start=True, lag=10),
    "fifo": Policy(push=True, priority=False),
    "triple": Policy(push=True, copies=3),
    "loss": Policy(push=True, loss="quarter"),
    "backup": Policy(300, push=True, loss="quarter"),
    "outage": Policy(push=True, loss="burst"),
    "outage_backup": Policy(300, push=True, loss="burst"),
}


def calendar(c):
    # One price drop per SKU. No information about other SKUs enters its timer.
    return [
        (BURST + c.offset if c.burst and i % 2 == 0 else 3001 + i * 75007 // c.n)
        for i in range(c.n)
    ]


def edits(c, starts):
    rows = []
    for i, t in enumerate(starts):
        if i % 2 == 0:
            rows.append((t - c.lead, i))
        # The first store-wide cosmetic edit precedes the flash correction by 2s.
        for k in range(c.noise):
            rows.append(((BURST + c.offset - c.lead - 2 + DAY * k // c.noise) % DAY, i))
    return sorted(rows)


def held_requests(changes):
    """A pending request can include every revision issued in its response second."""
    issued, cursor = 0, 0
    for t in sorted(set(changes)):
        while cursor + 300 < t:
            issued += 1
            cursor += 301
        issued += 1
        cursor = t + 1
    return issued + (DAY - cursor + 300) // 301


def delivery(c, p, starts):
    rows = sorted((t, i) for i, t in enumerate(starts)) if p.start else edits(c, starts)
    seen = defaultdict(int)
    inbox = []
    sent = lost = body = 0
    # SKU is OW-0000 ... OW-1023. Only the number of seq digits varies.
    base = len(b'{"sku":"OW-0000","seq":}')
    for t, i in rows:
        seen[i] += 1
        if p.push:
            sent += p.copies
            body += p.copies * (base + len(str(seen[i])))
            if (p.loss == "quarter" and i % 8 < 2) or (
                p.loss == "burst" and t == BURST + c.offset - c.lead
            ):
                lost += p.copies
            else:
                for delay in range(1, p.copies + 1):
                    inbox.append((t + delay + p.lag, i, seen[i]))
        if p.hold:
            inbox.append((t + 1, i, seen[i]))
        if p.period:
            # Periodic checks are issued at 0, P, 2P, ... while the watch is live.
            poll = ((t + p.period - 1) // p.period) * p.period
            if poll < DAY:
                inbox.append((poll + 1, i, seen[i]))
    if p.batch_push > 1:
        assert p.push and not p.loss and p.copies == 1
        sent = sum(
            (r + p.batch_push - 1) // p.batch_push
            for r in Counter(t for t, _ in rows).values()
        )
        # Array brackets plus commas. Single-record packets are arrays too.
        body += len(rows) + sent
    requests = (
        held_requests(t for t, _ in rows)
        if p.hold
        else (DAY + p.period - 1) // p.period
        if p.period
        else 0
    )
    return sorted(inbox), {
        "revision_rows": len(rows),
        "index_requests": requests,
        "subscribe_cancel": 2 * int(p.push),
        "outbound_attempts": sent,
        "lost": lost,
        "push_body_bytes": body,
    }


def replay(c, p, starts=None):
    starts = calendar(c) if starts is None else starts
    assert len(starts) == c.n and 0 < c.eligible <= WATCHERS
    assert c.sku_rate > 0 and c.cart_rate > 0 and p.batch_read > 0
    # The replay harness owns the actual starts. Only reads reveal a revised timer.
    alarm = [t if i % 2 else t + HOUR for i, t in enumerate(starts)]
    inbox, counts = delivery(c, p, starts)
    events = [(t, i, 0) for i, t in enumerate(alarm)] + inbox
    events.sort()
    high = [0] * c.n
    reads_by_sku = [0] * c.n
    suppressed = 0
    pending, due = {}, {}
    matched = set()
    carts = deque()
    hits = set()
    requests = reads = checks = stale = skipped = peak_q = peak_cart = 0
    clock = 0
    while events or pending or carts:
        if not pending and not carts:
            clock = max(clock, events[0][0])
        while events and events[0][0] <= clock:
            t, i, rev = heappop(events)
            if rev:
                if rev <= high[i]:
                    stale += 1
                    continue
                high[i] = rev
                if (p.first_only and reads_by_sku[i]) or (p.start and i in matched):
                    suppressed += 1
                    continue
            elif t != alarm[i]:
                continue
            elif p.priority:
                due[i] = None
            pending[i] = None
        take = min(len(pending), c.sku_rate * p.batch_read)
        requests += (take + p.batch_read - 1) // p.batch_read
        for _ in range(take):
            i = next(iter(due if due else pending))
            due.pop(i, None)
            del pending[i]
            reads += 1
            reads_by_sku[i] += 1
            # Snapshot at request start. A scheduled future read cannot be needed
            # before the response arrives because time is on a one-second grid.
            start = starts[i]
            if clock < start:
                if clock >= start - c.lead and alarm[i] != start:
                    alarm[i] = start
                    heappush(events, (start, i, 0))
            elif clock < start + c.duration and i not in matched:
                matched.add(i)
                alarm[i] = None
                carts.extend((clock + 1, i, j) for j in range(c.eligible))
        peak_q = max(peak_q, len(pending))
        used = 0
        while carts and carts[0][0] <= clock and used < c.cart_rate:
            _, i, j = carts.popleft()
            if clock + 2 >= starts[i] + c.duration:
                skipped += 1
                continue
            used += 1
            checks += 1
            hits.add((i, j))
        peak_cart = max(
            peak_cart, len(carts) - sum(1 for t, i, j in carts if t > clock)
        )
        clock += 1
    public = c.n + requests
    control = (
        counts["index_requests"]
        + counts["subscribe_cancel"]
        + counts["outbound_attempts"]
    )
    total = public + control + 3 * checks
    return hits, {
        **counts,
        "stale_notices": stale,
        "suppressed_notices": suppressed,
        "max_further_per_sku": max(reads_by_sku),
        "peak_public_waiting": peak_q,
        "peak_cart_waiting": peak_cart,
        "initial_reads": c.n,
        "further_skus": reads,
        "further_reads": requests,
        "expired_cart_queue": skipped,
        "cart_sessions": checks,
        "shared_total": total,
        "hits": len(hits),
        "advanced_hits": sum(i % 2 == 0 for i, j in hits),
        "opportunities": c.n * c.eligible,
    }


def compare(c, names):
    rows = {}
    baseline, _ = replay(c, POLICIES["timer"])
    push, _ = replay(c, POLICIES["push"])
    for name in names:
        hits, counts = replay(c, POLICIES[name])
        counts["lost_from_push"] = len(push - hits)
        counts["added_to_push"] = len(hits - push)
        counts["lost_from_timer"] = len(baseline - hits)
        counts["added_to_timer"] = len(hits - baseline)
        if not counts["peak_public_waiting"] and not counts["peak_cart_waiting"]:
            # Separate hosts each have their own queues. No contention here.
            private = 3 * counts["cart_sessions"]
            counts["eight_copies_if_no_contention"] = (
                counts["shared_total"] - private
            ) * WATCHERS + private
        rows[name] = counts
    return {"input": asdict(c), "policies": rows}


def phases():
    table = {}
    for period in (16, 17, 60, 300):
        row = Counter()
        for phase in range(period):
            start = 6000 + phase + 5
            hits, counts = replay(Case(n=1), Policy(period), [start])
            row["successes"] += len(hits)
            row["traffic"] += counts["shared_total"]
        table[str(period)] = dict(row)
    return table


def report():
    base = (
        "timer",
        "list16",
        "list60",
        "list300",
        "held",
        "push",
        "triple",
        "loss",
        "backup",
        "bound",
        "start",
        "start_loss",
        "start_late",
    )
    stress = (*base, "fifo", "outage", "outage_backup", "two", "eight", "packet")
    cases = {f"spread_{n}": compare(Case(n=n), base) for n in (4, 8, 16, 128, 1024)}
    for noise in (1, 24, 240):
        cases[f"spread_noise_{noise}"] = compare(
            Case(noise=noise),
            (
                "list16",
                "held",
                "push",
                "triple",
                "packet",
                "bound",
                "start",
                "start_loss",
                "start_late",
            ),
        )
    for tag, params in {
        "short": {},
        "offset": {"offset": 1},
        "room": {"cart_rate": 64},
        "long": {"duration": 60},
        "crowd": {"eligible": 8},
        "noise": {"noise": 1},
        "cart": {"eligible": 8, "sku_rate": 1024},
        "public": {"eligible": 8, "cart_rate": 8192},
        "early": {"lead": 65},
        "both": {"eligible": 8, "sku_rate": 1024, "cart_rate": 8192},
    }.items():
        cases["burst_" + tag] = compare(Case(n=1024, burst=True, **params), stress)
    return {
        "scope": "Synthetic 24h store, no real subscribers, alerts or measured network costs",
        "plan_sha256": sha256(PLAN.read_bytes()).hexdigest(),
        "cases": cases,
        "all_phases": phases(),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    doc = json.dumps(report(), indent=2, sort_keys=True) + "\n"
    if args.write:
        REPORT.write_text(doc, encoding="utf-8")
    elif doc != REPORT.read_text(encoding="utf-8"):
        raise SystemExit("Knock scale results differ")
    print("Knock scale cases verified")


if __name__ == "__main__":
    main()
