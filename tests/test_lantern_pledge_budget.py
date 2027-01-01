"""Independent checks of the finite coupon exposure model."""

import sys
import unittest
from collections import Counter
from itertools import product
from pathlib import Path
from random import Random

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from optional import lantern_pledge_budget as model


def oracle(policy, requests, uses, burst):
    """Enumerate timestamps and recompute eligibility from the whole history."""
    windows = []
    used = []
    decided = set()
    peak = liability = 0
    for now in sorted({at for at, _ in requests + uses}):
        active = {key for key, _, end in windows if end > now} - set(used)
        for t, key in uses:
            if t == now and key in active:
                active.remove(key)
                used.append(key)
        for t, key in requests:
            if t != now or key in decided:
                continue
            decided.add(key)
            if burst:
                unit = policy.hold_ms * burst
                lower = now - ((now * policy.concurrent) % unit) / policy.concurrent
                if sum(at >= lower for _, at, _ in windows) >= burst:
                    continue
            available = policy.budget_krw // 5000 - len(used)
            if (
                now + 600 <= policy.closes_ms
                and len(windows) < policy.issues
                and len(active) < min(policy.concurrent, available)
            ):
                windows.append((key, now, min(now + policy.hold_ms, policy.closes_ms)))
                active.add(key)
                peak = max(peak, len(active))
                liability = max(liability, 5000 * (len(active) + len(used)))
    return tuple(windows), tuple(used), peak, liability


class PledgeBudget(unittest.TestCase):
    def test_event_order_and_limits_against_oracle(self):
        rng = Random(150)
        for hold, slots, budget, cap in product(
            (600, 1301, 5000), (1, 3, 7), (4999, 5000, 25001, 150000), (0, 4, 20)
        ):
            policy = model.Policy(hold, 8000, slots, cap, budget)
            for burst in (None, 1, slots):
                requests = [
                    (rng.randrange(18) * 500, rng.randrange(14)) for _ in range(45)
                ]
                uses = [(rng.randrange(18) * 500, rng.randrange(14)) for _ in range(32)]
                row = model.simulate(policy, requests, uses, burst=burst)
                self.assertEqual(
                    (row.windows, row.used, row.peak_active, row.peak_liability),
                    oracle(policy, requests, uses, burst),
                )
                self.assertLessEqual(row.peak_liability, budget)
                self.assertLessEqual(row.spent, row.peak_liability)
                self.assertEqual(row.attempts, len(requests))
                self.assertEqual(
                    row.rejected + row.retries + len(row.windows), len(requests)
                )
                self.assertEqual(row.failed_uses + len(row.used), len(uses))

    def test_close_strict_expiry_and_use_once(self):
        p = model.Policy(closes_ms=9000)
        r = model.simulate(
            p,
            [(0, 1), (0, 2), (8400, 3), (8401, 4)],
            [(0, 1), (4999, 1), (4999, 1), (5000, 2), (9000, 3)],
        )
        self.assertEqual(r.windows, ((1, 0, 5000), (2, 0, 5000), (3, 8400, 9000)))
        self.assertEqual((r.used, r.failed_uses, r.spent), ((1,), 4, 5000))

    def test_expiry_frees_budget_but_use_does_not(self):
        p = model.Policy(budget_krw=5000)
        req = [(0, 0), (4999, 1), (5000, 1), (5000, 2)]
        expired = model.simulate(p, req)
        settled = model.simulate(p, req, [(4999, 0)])
        self.assertEqual(
            (expired.windows, expired.retries), (((0, 0, 5000), (2, 5000, 10000)), 1)
        )
        self.assertEqual((settled.windows, settled.rejected), (((0, 0, 5000),), 2))

    def test_campaign_totals_with_and_without_retries(self):
        for repeated in (True, False):
            for use in (0, 2, 5, 20):
                r = model.periods(model.Policy(), use, repeat=repeated)
                self.assertEqual(len(r.used), use if repeated else min(100, use * 24))
                self.assertEqual(r.retries, 460 if repeated else 0)
                self.assertEqual(
                    len(r.windows),
                    20
                    if repeated
                    else sum(min(20, max(0, 100 - i * use)) for i in range(24)),
                )
                self.assertEqual(
                    r.peak_liability,
                    100000 if repeated else min(500000, 5000 * (20 + 23 * use)),
                )
        self.assertEqual(model.periods(model.Policy(issues=100), 2).spent, 50000)
        self.assertEqual(
            model.periods(model.Policy(budget_krw=2400000), 20).spent, 2400000
        )

    def test_first_come_count_against_periodic_closed_form(self):
        for seconds, grants in zip(
            (1, 5, 15, 30, 60), (1200, 480, 160, 80, 40), strict=True
        ):
            row = model.simulate(model.Policy(hold_ms=seconds * 1000), model.stream())
            self.assertEqual(len(row.windows), grants)
            self.assertEqual(row.spent, 0)
            for delay in (0, 3000, 5000):
                observed = model.available(row.windows, delay)
                # At tick c the same-ms grant hasn't happened yet.
                period = seconds * 10
                expected = tuple(
                    sum(
                        i % period < 20 for i in range(c - period + delay // 100 + 1, c)
                    )
                    for c in range(601, 1201)
                )
                self.assertEqual(observed, expected)

    def test_spreading_changes_gaps_but_costs_the_single_burst(self):
        for burst, low, high, zeros in [
            (None, 0, 19, 144),
            (10, 4, 10, 0),
            (5, 5, 10, 0),
            (1, 7, 8, 0),
        ]:
            row = model.simulate(model.Policy(), model.stream(), burst=burst)
            self.assertEqual(
                (row.peak_active, row.peak_liability, len(row.windows)),
                (20, 100000, 480),
            )
            counts = model.available(row.windows, 3000)
            self.assertEqual(
                (min(counts), max(counts), sum(counts), Counter(counts)[0]),
                (low, high, 4560, zeros),
            )
            batch = model.simulate(
                model.Policy(), [(0, i) for i in range(20)], burst=burst
            )
            self.assertEqual(len(batch.windows), burst or 20)

    def test_change_counter_matches_actual_prefix_replays(self):
        requests = model.stream()
        for burst in (None, 1, 10):
            ledger = model.simulate(model.Policy(), requests, burst=burst)
            for change in (60100, 61900, 80900, 109300, 120000):
                earlier = [(t, key) for t, key in requests if t < change]
                uses = [(change + 3000, key) for _, key in earlier]
                stopped = model.simulate(model.Policy(), earlier, uses, burst=burst)
                self.assertEqual(
                    model.available(ledger.windows, 3000, [change]),
                    (len(stopped.used),),
                )

    def test_bad_limits_invalid(self):
        for kwargs in (
            {"hold_ms": 599},
            {"issues": True},
            {"budget_krw": -1},
            {"concurrent": 1.5},
        ):
            with self.assertRaises(ValueError):
                model.Policy(**kwargs)
        for burst in (True, 0, 21):
            with self.assertRaises(ValueError):
                model.simulate(model.Policy(), [], burst=burst)
        with self.assertRaises(ValueError):
            model.simulate(model.Policy(), [(-1, 0)])
        with self.assertRaises(ValueError):
            model.available((), -1)
        with self.assertRaises(ValueError):
            model.periods(model.Policy(), 21)


if __name__ == "__main__":
    unittest.main()
