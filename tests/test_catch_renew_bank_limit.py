"""Brute-force the observable calendar; do not require CSV files."""

import json
import random
import unittest
from itertools import product

from optional import catch_renew_bank_limit as lab
from optional import catch_renew_bank_limit_sparse as sparse


def calendar(values, cap=95):
    """Start with a previously observed low. Rebuild episode IDs from signs."""
    above = False
    n = 0
    masks = []
    for value in values:
        current = 0
        if value > cap:
            above = True
        elif value > 0:
            n += above
            current = (1 << (n - 1)) if n else 0
            above = False
        masks.append(current)
    return n, masks


def all_bookings(masks):
    """Every attainable set of episodes using one day per complete block."""
    result = {0}
    for end in range(7, len(masks) + 1, 7):
        candidates = set(masks[end - 7 : end])
        result = {seen | bit for seen in result for bit in candidates}
    return result


def inputs(values, pre=(100, 90)):
    records = list(lab.route([*pre, *values]))
    return [(i - len(pre), *rest) for i, *rest in records if i >= len(pre)]


def optimal_days(masks):
    """Pick the earliest unseen positive mask in each block; uses truth just for tests."""
    seen = 0
    days = []
    for end in range(7, len(masks) + 1, 7):
        t = next((i for i in range(end - 7, end) if masks[i] & ~seen), end - 1)
        seen |= masks[t]
        days.append(t)
    return days


def hit(masks, days):
    combined = 0
    for d in days:
        combined |= masks[d]
    return combined


def delayed_daily(values, cap):
    """Walk the clock, including silent days. Exclude today's values until paid."""
    n, masks = calendar(values, cap)
    if not n:
        return list(range(6, len(values), 7))
    seen = 0
    selected = []
    for now in range(len(values)):
        previous = masks[now - 1] if now else 0
        if len(selected) == now // 7 and (previous & ~seen or now % 7 == 6):
            selected.append(now)
            seen |= masks[now]
    return selected


class BankLimitTests(unittest.TestCase):
    def assess(self, values, cap=95, history=(100, 90)):
        n, masks = calendar(values, cap)
        end = len(values) // 7 * 7
        windows = lab.links(masks, end, n)
        outcomes = all_bookings(masks)
        ceiling = max(x.bit_count() for x in outcomes)
        rows = inputs(values[:end], history)
        days = optimal_days(masks)
        self.assertEqual(hit(masks, days).bit_count(), ceiling)
        for name in ("daily", "pulse"):
            self.assertEqual(lab.decisions(rows, values[:end], cap, name, 0), days)
        compressed = [
            (day - len(history), *rest)
            for day, *rest in sparse.route([*history, *values[:end]])
            if day >= len(history)
        ]
        for name in ("limited", "pulse"):
            self.assertEqual(
                lab.decisions(compressed, values[:end], cap, name, 0), days
            )
        self.assertEqual(
            lab.decisions(rows, values[:end], cap, "daily", 1),
            delayed_daily(values[:end], cap),
        )
        baseline = hit(masks, lab.decisions(rows, values[:end], cap, "pair", 0))
        for prior in (0, baseline):
            best, misses = lab.allocate(windows, prior)
            self.assertEqual(best & prior, prior)
            self.assertIn(best, outcomes)
            self.assertEqual(best.bit_count(), ceiling)
            self.assertEqual(sum(misses.values()) + prior.bit_count(), n)
            self.assertEqual(prior.bit_count() + misses["added"], ceiling)

    def test_two_weeks_with_all_first_week_paths(self):
        for first in product((-1, 90, 100), repeat=7):
            self.assess([*first, 90, -1, 100, 88, 100, 90, -1, 90, 100, 90])

    def test_random_sparse_multiweek_and_tails(self):
        rng = random.Random(284)
        for _ in range(850):
            cap = rng.randrange(3, 16)
            pre = [cap + 1] + [rng.randrange(-3, 18) for _ in range(7)] + [cap]
            values = [rng.randrange(-3, 18) for _ in range(rng.randrange(43))]
            self.assess(values, cap, pre)

    def test_peak_reset_cannot_clear_weekly_spend(self):
        seq = [100, 90, 100, 90, 90, 90, 90, 90, 100, 100, 100, 100, 100, 100]
        rows = inputs(seq)
        self.assertEqual(lab.decisions(rows, seq, 95, "limited", 0), [1, 13])
        self.assertEqual(lab.decisions(rows, seq, 95, "pulse", 0), [1, 7])

    def test_spill_from_an_old_drop_can_pay_again(self):
        seq = [100, 90, 100, 90, 90, -1, -1, -1, -1, -1, 90, 100, 90, 90] + [90] * 7
        rows = inputs(seq)
        self.assertEqual(lab.decisions(rows, seq, 95, "pulse", 0), [1, 10, 14])
        self.assess(seq)

    def test_disjoint_misses_and_augmenting_paths(self):
        # The earlier claim must move twice for episode 1 to fit.
        table = [[0], [0, 1], [1, 2], [2, 3], [3], []]
        best, misses = lab.allocate(table, (1 << 2) | (1 << 3) | 1)
        self.assertEqual(best, 15)
        self.assertEqual(
            misses, {"added": 1, "contended": 0, "tail_only": 1, "one_week": 1}
        )
        self.assertEqual(lab.allocate([[0], [0, 1], [1]], 5)[1]["contended"], 1)
        with self.assertRaises(ValueError):
            lab.allocate([[0], [0]], 3)

    def test_only_paid_prices_are_accessed(self):
        class Tape:
            def __init__(self):
                self.log = []

            def __len__(self):
                return 14

            def __getitem__(self, index):
                self.log.append(index)
                return 90

        seq = [100, 90, 100, 90, 90, 90, 90] + [90] * 7
        tape = Tape()
        choices = lab.decisions(inputs(seq), tape, 95, "pulse", 0)
        self.assertEqual(tape.log, choices)
        for t in range(1, len(seq) + 1):
            self.assertEqual(inputs(seq[:t]), inputs([*seq[:t], 7000])[:-1])

    def test_tampered_results_fail(self):
        out = json.loads(lab.RESULT.read_bytes())
        lab.verify(out)
        out["q3"]["misses"]["added"] += 1
        with self.assertRaises(ValueError):
            lab.verify(out)

    def test_first_observation_after_seven_days_inclusive(self):
        seq = [100, 90, 100, 90] + [-1] * 12 + [90, 90]
        rows = list(sparse.route(seq))
        self.assertEqual(rows[-2][-2:], (True, True))
        self.assertEqual(rows[-1][-2:], (False, False))
        # Recovery to the exact upper endpoint excludes that private limit.
        rises = list(sparse.route([100, 90, 100, 90, 100, 99, 99]))
        self.assertEqual(rises[4][-2:], (True, False))
        # Active intervals overlap for the two most recent qualifying drops.
        self.assertEqual(rises[6][-2:], (True, True))

    def test_cap_union_and_separation(self):
        self.assertEqual(
            sparse.merge([(4, 8), (2, 3), (8, 9), (5, 6)]), [(2, 3), (4, 9)]
        )
        # Monotone reductions never cross the same private limit twice.
        self.assertEqual(list(sparse.route([100, 90, 80, 80]))[-1][-2:], (True, False))

    def test_sparse_traffic_is_bounded(self):
        out = json.loads(sparse.RESULT.read_bytes())
        sparse.verify(out)
        out["q3"]["traffic"]["range"]["bytes"] = 0
        with self.assertRaises(ValueError):
            sparse.verify(out)
