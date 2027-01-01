"""Independent chronological replay of broker refusals, receipts and budgets."""

import json
import unittest
from itertools import product

from optional import catch_renew_bank_sync as sync
from optional import catch_renew_bank_sync_follow as follow


def signals(prices, blocked, cap=95):
    _, drops, _ = sync.bank.trace(prices, 90, cap)
    return sync.publish(
        prices,
        drops,
        cap,
        (8, 9),
        [20240701 + t for t in range(len(prices))],
        0,
        lambda t: t not in blocked,
    )


def forward(prices, failed, gate):
    pending = {}
    sent = []
    prev = 90
    for i, value in enumerate(prices):
        if 0 < value < prev:
            pending[i] = (prev, value)
        if value > 0:
            prev = value
        eligible = []
        for origin, (high, low) in list(pending.items()):
            if i - origin > 7:
                del pending[origin]
                continue
            if gate and value <= 0:
                continue
            if gate:
                low = max(prices[origin : i + 1])
                if low >= high:
                    del pending[origin]
                    continue
            if i in failed:
                continue
            if low <= 95 < high:
                eligible.append(origin)
            del pending[origin]
        if eligible:
            sent.append((i, max(eligible)))
    return sent


def calendar(prices, notes, rule):
    book = dict(notes)
    retry = {}
    funds = 0
    rows = []
    for today, p in enumerate(prices):
        if today % 7 == 0 and today + 7 <= len(prices):
            funds = min(2, funds + 1)
        if today in book:
            origin = book[today]
            retry.clear()
            if funds > 0:
                rows.append((today, origin, False))
                funds -= 1
                if p <= 0:
                    retry[today + 1 if rule == "tomorrow" else origin + 7] = origin
        elif today in retry and funds:
            rows.append((today, retry[today], True))
            funds -= 1
    return rows


class BrokerRecovery(unittest.TestCase):
    def test_sparse_reminders_match_daily_cashbook(self):
        import random

        rng = random.Random(400)
        for _ in range(600):
            prices = [
                rng.choice((-1, -1, 90, 110)) for _ in range(rng.randrange(1, 90))
            ]
            notes = {
                d: max(0, d - rng.randrange(5))
                for d in range(len(prices))
                if rng.random() < 0.14
            }
            events = sorted(notes.items())
            for mode, keep in follow.RULES.values():
                rows = []
                funds = 0
                expiry = -1
                origin = -1
                for today, v in enumerate(prices):
                    if today % 7 == 0 and today + 7 <= len(prices):
                        funds = min(2, funds + 1)
                    if today in notes:
                        expiry = today + keep
                        origin = notes[today]
                    if expiry < today or not funds:
                        continue
                    revisit = (mode != "enrolled" and today % 7 == origin % 7) or (
                        mode != "origin" and today % 7 == 6
                    )
                    if today in notes or revisit:
                        rows.append((today, origin))
                        funds -= 1
                        if v > 0:
                            expiry = -1
                self.assertEqual(follow.paid(prices, events, mode, keep), rows)

    def test_followup_audit(self):
        doc = json.loads(follow.RESULT.read_bytes())
        follow.verify(doc)
        doc["2024"]["runs"]["late"]["either_21"]["same"] = 10**9
        with self.assertRaises(ValueError):
            follow.verify(doc)

    def test_forward_equivalence(self):
        failed = {0, 1, 2, 6, 7, 8, 14}
        for first in product((-1, 90, 100), repeat=7):
            prices = list(first) + [100, 90, -1, 90, -1, 100, 95, -1, 95]
            records, _ = signals(prices, failed)
            for name in ("repeat", "range"):
                self.assertEqual(
                    records[name], forward(prices, failed, name == "range")
                )
            for lag in (0, 1):
                events = [(t + lag, i) for t, i in records["range"]]
                for rule in ("tomorrow", "weekday"):
                    self.assertEqual(
                        sync.paid(prices, events, rule), calendar(prices, events, rule)
                    )

    def test_cost_invariant_under_device_settings(self):
        prices = [110, 90, 103, 91, 92, -1, 90]
        events, bill = signals(prices, {1, 2, 3})
        self.assertEqual(events["repeat"], [(4, 3)])
        self.assertEqual(events["range"], [(4, 3)])
        for cap in (0, 90, 110):
            self.assertEqual(signals(prices, {1, 2, 3}, cap)[1], bill)

    def test_no_retry_until_explicit_failure(self):
        _, bill = signals([100, 90, 90, 90, 90, 90, 90], set())
        self.assertEqual(bill["range"]["attempts"], 1)
        self.assertEqual(bill["range"]["reply"], len(b"[8,9,20240702,0]\n"))
        self.assertEqual(bill["range"]["bytes"], len(b"[8,9,20240702,100,90]\n"))
        self.assertFalse(bill["two"]["reply"])

    def test_missed_quote_and_stale_eligibility(self):
        events, _ = signals([100, 90, 97, 93, 93], {1, 2})
        self.assertEqual(events["range"], [(3, 3)])
        events, _ = signals([100, 90, 97, 98, 99], {1})
        self.assertEqual(events["repeat"], [(2, 1)])
        self.assertEqual(events["range"], [])
        events, _ = signals([100, 90, -1, 90], {1})
        self.assertEqual(events["range"], [(3, 1)])

    def test_last_day_and_partial_week(self):
        for gap in (6, 7):
            rows, _ = signals([100, 90] + [-1] * gap + [90], {1})
            self.assertEqual(rows["range"], [(8, 1)] if gap == 6 else [])
        events = [(0, 0), (3, 3), (7, 7), (14, 14)]
        self.assertEqual(
            sync.paid([90] * 15, events, "tomorrow"), [(0, 0, False), (7, 7, False)]
        )
        self.assertEqual(sync.paid([90] * 6, events, "tomorrow"), [])

    def test_fresh_signal_overrides_delayed_retry(self):
        prices = [90] * 18
        prices[7] = -1
        rows = sync.paid(prices, [(7, 6), (8, 7)], "tomorrow")
        self.assertEqual(rows, [(7, 6, False), (8, 7, False)])
        rows = sync.paid(prices, [(7, 6)], "weekday")
        self.assertEqual(rows, [(7, 6, False), (13, 6, True)])

    def test_audit(self):
        doc = json.loads(sync.RESULT.read_bytes())
        sync.verify(doc)
        doc["2025"]["runs"]["both"]["range"]["hit"] += 1
        with self.assertRaises(ValueError):
            sync.verify(doc)
