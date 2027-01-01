"""Paired synthetic experiments on final quote timing under device stalls."""

import argparse
import json
from collections import Counter
from heapq import heapify, heappop, heappush
from random import Random
from typing import NamedTuple

from . import field, merchant_changes, scale

REPORT = field.REPORT.with_name("delivery.json")
SEEDS = (91121, 92143, 93179, 94157, 95107)
RATES = (0, 5, 20, 100)
FOLLOWUP_SEEDS = (96131, 97151, 98179)
FOLLOWUP = {
    "early": {},
    "late": {"late": True},
    "refresh": {"late": True, "refresh": True},
    "refresh_fresh": {"late": True, "refresh": True, "fresh": True},
}
ARMS = {
    "early": {},
    "early_cancel": {"cancel": True},
    "late": {"late": True},
    "late_cancel": {"late": True, "cancel": True},
    "late_fresh": {"late": True, "fresh": True},
    "opaque": {"late": True, "opaque": True},
    "opaque_fresh": {"late": True, "opaque": True, "fresh": True},
}


class Run(NamedTuple):
    trace: field.Trace
    wakes: int
    arrivals: int
    coalesced: int
    relays: int
    cancelled: int
    stale: int
    finals: int
    refreshes: int = 0


def play(
    c,
    *,
    late=False,
    cancel=False,
    opaque=False,
    fresh=False,
    stall=0,
    refresh=False,
    repeat_stall=0,
):
    """Dispatch one candidate at a time. Only the scheduler knows the extra stall."""
    if (
        stall not in (0, 14)
        or repeat_stall not in (0, 14)
        or ((opaque or fresh or refresh) and not late)
        or (refresh and opaque)
    ):
        raise ValueError("Invalid delivery settings")
    queries, receipts = [], []
    if not c.opt_in:
        return Run(field.Trace(queries, receipts, 0), 0, 0, 0, 0, 0, 0, 0)
    # Same display-first tie order as field.play. Relay delivery also loses ties.
    show, refresh_quote, prepare, arrive, invalidate, hint, retry, clock = range(8)
    queue = [(at, hint, rev, 0) for _, rev, at in c.packets if at >= 0]
    queue.extend((j * field.DAY // 4, clock, 0, 0) for j in (1, 3))
    heapify(queue)
    seen, forwarded = set(), set()
    newest = device_floor = candidate = 0
    wakes = arrivals = coalesced = relays = cancelled = stale = finals = 0
    pending = False
    refreshes = 0
    while queue:
        now, action, ref, stamp = heappop(queue)
        if action == show:
            pending = False
            quote = c.revisions[ref]
            if now >= c.revoke or now >= quote.expires:
                continue
            if cancel and device_floor > ref:
                cancelled += 1
                continue
            if (
                refresh
                and now - stamp > 1
                and not refreshes
                and len(queries) < scale.CAP
            ):
                pending = True
                refreshes += 1
                heappush(queue, (now, refresh_quote, ref, 0))
                continue
            if fresh and now - stamp > 1:
                stale += 1
                continue
            receipts.append((now, quote.price + quote.delivery + quote.fees, ref))
            break
        if action == invalidate:
            device_floor = max(device_floor, ref)
            continue
        if action == arrive:
            arrivals += 1
            if now >= c.revoke or (not opaque and now >= c.revisions[ref].expires):
                pending = False
                continue
            heappush(queue, (now + (14 if late else 0), prepare, ref, stamp))
            continue
        if action in (prepare, refresh_quote):
            pending = False
            if now >= c.revoke or len(queries) >= scale.CAP:
                continue
            got = field.read(c, now, False, bypass=True)
            queries.append((now, got))
            finals += 1
            if opaque:
                newest = max(newest, got)
                if got < 0 or got < ref:
                    if stamp < 2:
                        heappush(
                            queue, (now + 300 * (1 + 2 * stamp), retry, ref, stamp + 1)
                        )
                    continue
            if got < 0 or not field.accepts(c.revisions[got], now, c.currency, c.limit):
                continue
            candidate, pending = got, True
            delay = repeat_stall if action == refresh_quote else stall
            heappush(queue, (now + (1 if late else 15) + delay, show, got, now))
            continue
        if now >= c.revoke:
            continue
        if pending:
            if action == hint:
                coalesced += 1
                if cancel and ref > candidate and ref not in forwarded:
                    relays += 1
                    forwarded.add(ref)
                    heappush(queue, (field.arrival(c, now), invalidate, ref, 0))
            continue
        if len(queries) >= scale.CAP:
            continue
        if action == hint:
            if ref in seen or ref <= newest:
                continue
            seen.add(ref)
        if action == retry and ref and newest >= ref:
            continue
        if queries and now == queries[-1][0]:
            continue
        candidate = ref
        if not opaque:
            got = field.read(c, now, False)
            queries.append((now, got))
            newest = max(newest, got)
            if got < 0 or got < ref:
                if stamp < 2:
                    heappush(
                        queue, (now + 300 * (1 + 2 * stamp), retry, ref, stamp + 1)
                    )
                continue
            if not field.accepts(c.revisions[got], now, c.currency, c.limit):
                continue
            candidate = got
        pending = True
        wakes += 1
        heappush(queue, (field.arrival(c, now), arrive, candidate, stamp))
    trace = field.Trace(queries, receipts, wakes)
    return Run(
        trace, wakes, arrivals, coalesced, relays, cancelled, stale, finals, refreshes
    )


def observe(case, truth, stall, arms=ARMS, repeat_stall=0):
    c = merchant_changes.apply(case, disclose=True, current=True)
    runs = {
        name: play(c, stall=stall, repeat_stall=repeat_stall, **args)
        for name, args in arms.items()
    }
    control = field.play(c, "adaptive", scale.CAP, final="checkout", gap=15 + stall)
    if control != runs["early"].trace:
        raise ValueError(f"Early control diverged on {c.id}")
    received = sum(at >= 0 for _, _, at in c.packets)
    outcomes = {}
    for name, run in runs.items():
        score = field.grade(case, truth, run.trace)
        if score.duplicates or score.unauthorized or len(run.trace.queries) > scale.CAP:
            raise ValueError(f"Decision invariant failed for {name} on {c.id}")
        outcomes[name] = scale.Outcome(
            run.trace, score, run.finals, len(c.packets), received
        )
    return runs, outcomes


class Summary:
    def __init__(self, arms=ARMS):
        self.arms = {name: field.Totals() for name in arms}
        self.pairs = {name: Counter() for name in arms if name != "early"}
        self.work = {name: Counter() for name in arms}
        self.stalled = 0

    def add(self, eligible, stall, runs, outcomes):
        self.stalled += bool(stall)
        for name, run in runs.items():
            obs = outcomes[name]
            self.arms[name].add(
                eligible, obs.callbacks, obs.received, obs.trace, obs.score
            )
            counts = self.work[name]
            for key in Run._fields[1:]:
                counts[key] += getattr(run, key)
            counts["abandoned"] += run.arrivals - len(obs.trace.receipts)
            if name != "early":
                scale.compare(self.pairs[name], obs, outcomes["early"])

    def result(self):
        arms = {}
        for name, totals in self.arms.items():
            counts = totals.result() | self.work[name]
            counts["requests_and_device_messages"] = (
                counts["requests"] + counts["wakes"] + counts["relays"]
            )
            arms[name] = counts
        return {"stalled": self.stalled, "arms": arms, "vs_early": self.pairs}


def followup(count, merchants):
    rates = (0, 20, 100)
    panels = {rate: Summary(FOLLOWUP) for rate in rates}
    for seed in FOLLOWUP_SEEDS:
        rng = Random(3000000 + seed)
        for case in field.histories("holdout", seed, count, merchants):
            stall = 14 if rng.randrange(100) < 20 else 0
            repeat = rng.randrange(100)
            truth = field.oracle(case)
            ordinary = observe(case, truth, stall, FOLLOWUP)
            repeated = observe(case, truth, stall, FOLLOWUP, 14) if stall else ordinary
            for rate in rates:
                panel = repeated if repeat < rate else ordinary
                panels[rate].add(bool(truth), stall, *panel)
    return {
        "seeds": list(FOLLOWUP_SEEDS),
        "first_stall_percent": 20,
        "by_repeat_percent": {
            str(rate): panel.result() for rate, panel in panels.items()
        },
    }


def generate(seeds=SEEDS, count=field.CASES, merchants=None):
    panels = {str(rate): Summary() for rate in RATES}
    by_seed = {}
    for seed in seeds:
        rng = Random(3000000 + seed)
        marks = {str(rate): Counter() for rate in RATES}
        for c in field.histories("holdout", seed, count, merchants):
            draw = rng.randrange(100)
            truth = field.oracle(c)
            scenarios = {stall: observe(c, truth, stall) for stall in (0, 14)}
            for rate in RATES:
                stall = 14 if draw < rate else 0
                runs, outcomes = scenarios[stall]
                panels[str(rate)].add(bool(truth), stall, runs, outcomes)
                for name in ("early", "late"):
                    marks[str(rate)][name + "_timely"] += outcomes[name].timely
                    marks[str(rate)][name + "_invalid"] += outcomes[name].score.invalid
        by_seed[str(seed)] = marks
    return {
        "synthetic": True,
        "seed_counts": by_seed,
        "read_cap": scale.CAP,
        "followup": followup(count, merchants),
        "stall_s": 14,
        "by_stall_percent": {key: panel.result() for key, panel in panels.items()},
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    report = generate()
    data = (
        json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n"
    ).encode()
    if args.check:
        if not REPORT.exists() or REPORT.read_bytes() != data:
            raise SystemExit("Stored delivery results missing or inconsistent")
    else:
        REPORT.write_bytes(data)
    for rate, panel in report["by_stall_percent"].items():
        print(rate, "percent stall", panel["vs_early"]["late"])
