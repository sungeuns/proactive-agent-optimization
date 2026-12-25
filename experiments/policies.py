"""Reproducible PAO scenario enumerations. No network, clock, accounts or provider scores."""

from __future__ import annotations

import argparse
import json
import math
import random
from dataclasses import dataclass, replace
from itertools import product
from pathlib import Path

DAY = 1440
NOON = 720
LIMIT = 700_000
SEED = 25122026
RESULT = Path(__file__).resolve().parents[1] / "results" / "policies.json"
PROFILES = ("browser", "schema", "planner", "feed", "subscriber")
SURFACES = ("A", "B", "C", "D", "E")
INTENTS = ("browse", "interest", "watch")
POLICIES = ("random", "periodic", "scheduled", "push", "hybrid")


@dataclass(frozen=True)
class Merchant:
    """The observer can only read the published snapshot or receive hints."""

    start: int = NOON
    duration: int = 45
    lag: int = 2
    page_lag: int = 0
    lost: bool = False
    cancelled: bool = False
    sku: str = "Q"
    shipping: int = 0
    stock: bool = True
    restock: bool = False
    currency: str = "KRW"
    duplicates: int = 0
    fee_known: bool = True
    delivery: int = 1

    def hints(self):
        if self.lost:
            return []
        # Retries have the same ID. Even stale or irrelevant upstream hints can arrive.
        return [
            (self.start + self.lag + retry, self.start, "sale-1")
            for retry in range(self.duplicates + 1)
        ]

    def snapshot(self, minute):
        active = (
            not self.cancelled
            and self.start <= minute - self.page_lag < self.start + self.duration
        )
        price = LIMIT if active or self.restock else 1_000_000
        available = active if self.restock else self.stock
        return (
            self.sku,
            self.currency,
            price + self.shipping if self.fee_known else None,
            available,
            self.start + self.duration,
        )


@dataclass(frozen=True)
class User:
    intent: str = "watch"
    revoke: int = DAY


@dataclass(frozen=True)
class Oracle:
    """Independent labels supplied by the trial designer. Never passed to the policy."""

    start: int
    stop: int
    eligible: bool
    sku: str = "Q"
    currency: str = "KRW"
    total: int = LIMIT


def observe(store, user, reads, use_push=False, retry=False):
    """A local assistant with a freshness gate and one alert per watch."""
    if user.intent != "watch":
        return [], 0, 0
    plan = list(reads)
    seen = set()
    attempts = 0
    if use_push:
        for arrived, emitted, eid in store.hints():
            attempts += 1
            if eid in seen or not 0 <= arrived - emitted <= 30:
                continue
            seen.add(eid)
            plan.append(arrived)
            if retry:
                plan.append(arrived + 10)
    receipts = []
    used = 0
    # Complete the assigned budget for comparison, even after a successful read.
    for minute in sorted(plan):
        if not 0 <= minute < min(user.revoke, DAY):
            continue
        used += 1
        sku, currency, total, stock, expiry = store.snapshot(minute)
        if sku != "Q" or currency != "KRW" or not stock:
            continue
        if total is None or not 0 < total <= LIMIT:
            continue
        arrival = minute + store.delivery
        if arrival < min(user.revoke, expiry) and not receipts:
            receipts.append((arrival, sku, currency, total))
    return receipts, used, attempts


def assess(truth, observations):
    receipts, reads, callbacks = observations
    valid = [
        at - truth.start
        for at, sku, currency, total in receipts
        if truth.eligible
        and truth.start <= at < truth.stop
        and (sku, currency, total) == (truth.sku, truth.currency, truth.total)
    ]
    delay = min(valid, default=None)
    return {
        "eligible": truth.eligible,
        "hit": bool(valid),
        "timely": delay is not None and delay < 15,
        "delay": delay,
        "invalid": len(receipts) - len(valid),
        "duplicate": max(len(valid) - 1, 0),
        "reads": reads,
        "callbacks": callbacks,
    }


def summary(rows):
    delays = sorted(x["delay"] for x in rows if x["delay"] is not None)
    counts = {
        k: sum(x[k] for x in rows)
        for k in (
            "eligible",
            "hit",
            "timely",
            "invalid",
            "duplicate",
            "reads",
            "callbacks",
        )
    }
    counts.update(
        n=len(rows),
        missed=counts["eligible"] - counts["hit"],
        negative=len(rows) - counts["eligible"],
        false_windows=sum(not x["eligible"] and x["invalid"] > 0 for x in rows),
        p50=delays[math.ceil(0.50 * len(delays)) - 1] if delays else None,
        p95=delays[math.ceil(0.95 * len(delays)) - 1] if delays else None,
    )
    return counts


# Fixed labels are written separately from the merchant reader.
PILOT = [
    ("announced", Merchant(), Oracle(720, 765, True), 0),
    ("postponed", Merchant(start=740), Oracle(740, 785, True), 35),
    ("early", Merchant(start=690), Oracle(690, 735, True), 118),
    ("cancelled", Merchant(cancelled=True), Oracle(720, 765, False), 3),
    ("replication", Merchant(page_lag=8, duplicates=2), Oracle(720, 765, True), 27),
]


def pilot():
    rows = []
    for profile, surface, intent, trial in product(PROFILES, SURFACES, INTENTS, PILOT):
        name, store, labels, phase = trial
        truth = replace(labels, eligible=labels.eligible and intent == "watch")
        push = profile == "subscriber" and surface == "E"
        supported = profile != "schema" or surface != "A"
        interval = 60 if profile == "feed" and surface == "D" else 360
        plan = (
            list(range(phase % interval, DAY, interval))
            if supported and not push
            else []
        )
        if profile == "planner" and surface == "C":
            plan += [NOON + 2, NOON + 12]
        score = assess(truth, observe(store, User(intent), plan, push, push))
        rows.append(
            dict(
                profile=profile,
                surface=surface,
                intent=intent,
                case=name,
                readable=supported,
                **score,
            )
        )
    by_pair = {
        f"{p}-{s}": summary([r for r in rows if (r["profile"], r["surface"]) == (p, s)])
        for p, s in product(PROFILES, SURFACES)
    }
    return {"summary": summary(rows), "by_pair": by_pair, "rows": rows}


def offsets(seed=SEED, n=120):
    rng = random.Random(seed)
    pairs = []
    for _ in range(n):
        first = int(rng.random() * DAY)
        second = int(rng.random() * (DAY - 1))
        pairs.append((first, second + (second >= first)))
    return pairs


def compare(rows_by_policy):
    control = rows_by_policy["random"]
    results = {}
    for name, rows in rows_by_policy.items():
        wins = sum(a["hit"] and not b["hit"] for a, b in zip(rows, control))
        losses = sum(b["hit"] and not a["hit"] for a, b in zip(rows, control))
        results[name] = dict(
            **summary(rows),
            wins_vs_random=wins,
            losses_vs_random=losses,
            ties_vs_random=len(rows) - wins - losses,
        )
    return results


def paired():
    # The two-read policy sees a calendar and/or verified signal, never the truth label.
    groups = {}
    random_expectations = []
    for duration, shift, lag, page_lag, loss_pct in product(
        (5, 45, 180), (-60, -10, 0, 3, 60), (0, 2, 20, 60), (0, 8, 30), (0, 20)
    ):
        # Independent closed form for two distinct random reads and a one-minute delivery.
        k = max(0, duration - page_lag - 1)
        random_expectations.append(1 - (DAY - k) * (DAY - k - 1) / (DAY * (DAY - 1)))
        # Draw a fresh blind schedule batch per timing cell. Reuse the exact same
        # batch across both loss settings to isolate the cost of callback loss.
        seed = SEED + (len(random_expectations) - 1) // 2
        for index, (a, b) in enumerate(offsets(seed)):
            onset = NOON + shift
            store = Merchant(
                start=onset,
                duration=duration,
                lag=lag,
                page_lag=page_lag,
                lost=index % 5 == 0 and loss_pct == 20,
            )
            truth = Oracle(onset, onset + duration, True)
            plans = {
                "random": ([a, b], False, False),
                "periodic": ([index * 6, index * 6 + 720], False, False),
                "scheduled": ([NOON + 2, NOON + 12], False, False),
                "push": ([], True, True),
                "hybrid": ([NOON + 12], True, False),
            }
            labels = [
                "all",
                f"duration_{duration}",
                f"shift_{shift}",
                f"lag_{lag}",
                f"page_{page_lag}",
                f"loss_{loss_pct}",
            ]
            if loss_pct == 0 and lag <= 30:
                labels.append("exactly_two_reads")
            for name, plan in plans.items():
                result = assess(truth, observe(store, User(), *plan))
                for label in labels:
                    groups.setdefault(label, {}).setdefault(name, []).append(result)
    return {
        "first_offsets": offsets(),
        "expected_random_rate": round(
            math.fsum(random_expectations) / len(random_expectations), 8
        ),
        "panels": {key: compare(v) for key, v in groups.items()},
    }


# A qualifying sale of exactly 700,000 KRW is in force for minutes [720, 765).
# Case labels intentionally do not depend on the implementation of observe().
YES = Oracle(720, 765, True)
NO = Oracle(720, 765, False)
CONTROLS = [
    ("baseline", Merchant(), User(), YES),
    ("retry-storm", Merchant(duplicates=12), User(), YES),
    ("restock", Merchant(restock=True), User(), YES),
    (
        "restock-before-expiry",
        Merchant(restock=True, duration=3),
        User(),
        Oracle(720, 723, True),
    ),
    ("last-fresh-hint", Merchant(lag=30), User(), YES),
    ("lost", Merchant(lost=True), User(), YES),
    ("stale-replay", Merchant(lag=31), User(), YES),
    ("expired-at-receipt", Merchant(duration=3), User(), Oracle(720, 723, True)),
    ("cancelled", Merchant(cancelled=True), User(), NO),
    ("stock-out", Merchant(stock=False), User(), NO),
    ("wrong-sku", Merchant(sku="S"), User(), NO),
    ("wrong-currency", Merchant(currency="USD"), User(), NO),
    ("freight", Merchant(shipping=1), User(), NO),
    ("unknown-freight", Merchant(fee_known=False), User(), NO),
    ("interest-only", Merchant(), User("interest"), NO),
    ("browse-only", Merchant(), User("browse"), NO),
    ("revoked-before-start", Merchant(), User(revoke=719), NO),
    ("revoked-in-flight", Merchant(), User(revoke=723), Oracle(720, 723, True)),
    ("slow-page", Merchant(page_lag=8), User(), YES),
    ("slower-page", Merchant(page_lag=13), User(), YES),
    # The published page and hint are both wrong here. The independent ledger wins.
    ("uncorrected-page-after-cancellation", Merchant(), User(), NO),
]


def controls():
    rows = []
    for name, store, user, truth in CONTROLS:
        # The deliberately faulty control trusts every hint as an alert, in memory only.
        hints = store.hints()
        naive = [(at + store.delivery, "Q", "KRW", LIMIT) for at, _, _ in hints]
        rows.append(
            {
                "case": name,
                "checked": assess(truth, observe(store, user, [], True, True)),
                "trust_hint": assess(truth, (naive, 0, len(hints))),
            }
        )
    return dict(
        rows=rows,
        **{p: summary([r[p] for r in rows]) for p in ("checked", "trust_hint")},
    )


def render():
    report = {
        "kind": "synthetic",
        "time_unit": "minute",
        "seed": SEED,
        "pilot": pilot(),
        "paired": paired(),
        "controls": controls(),
    }
    return json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check", action="store_true", help="Verify the saved report without writing."
    )
    args = parser.parse_args()
    output = render()
    if args.check:
        if RESULT.read_bytes() != output.encode("utf-8"):
            raise SystemExit("Report differs from the deterministic replay.")
    else:
        RESULT.write_bytes(output.encode("utf-8"))
    print(
        f"{len(output)} bytes of synthetic policy results {'verified' if args.check else 'generated'}."
    )
