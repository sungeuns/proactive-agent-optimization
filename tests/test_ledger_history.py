"""Synthetic, exhaustive and saved-ledger controls. No requests or raw inputs."""

import json
import unittest
from itertools import product

from optional import ledger_history as history


def observe(sequence):
    state = history.State()
    for t, price in enumerate(sequence, start=1):
        state.read(10 * t, price, 100)
    return state


def score(state, saved=10, cap=80):
    return history.classify(
        state, saved, cap, history.compress([(t, p) for t, p, _ in state.closed])
    )


class ReplayTest(unittest.TestCase):
    def test_seller_skips_observations(self):
        full = observe([100, 70, 100, 70])
        partial = observe([100, 100, 70])
        self.assertFalse(history.guard(full, 10, 80))
        self.assertTrue(history.guard(partial, 10, 80))

    def test_unobserved_opening_never_reclassified(self):
        stale = observe([80, 75, 80])
        self.assertIsNone(score(stale))
        now = observe([80, 75, 100, 80])
        self.assertEqual(now.closed, [])
        self.assertTrue(score(now)["first_sale"])

    def test_same_sale_reprice_keeps_low(self):
        s = observe([100, 90, 75, 90, 100, 80])
        self.assertEqual(s.closed, [(20, 75, 90)])
        self.assertTrue(score(s)["opening_wrong"])
        self.assertTrue(score(s)["prior_under"])
        self.assertFalse(score(s)["first_in_cap"])

    def test_later_but_first_eligible(self):
        s = observe([100, 81, 100, 80])
        self.assertTrue(score(s)["overblocked"])
        self.assertFalse(score(s)["first_sale"])
        self.assertTrue(score(s)["first_in_cap"])

    def test_older_eligible_after_two_intervening_sales(self):
        s = observe([100, 80, 100, 90, 100, 95, 100, 79])
        self.assertTrue(score(s)["last_two_wrong"])
        self.assertFalse(score(s)["suffix_wrong"])
        self.assertTrue(score(s)["prune_with_active_wrong"])

    def test_before_registration_and_explicit_boundary(self):
        s = observe([100, 70, 100, 80, 100, 75])
        self.assertTrue(score(s, 20)["all_time_low_dated_wrong"])
        self.assertTrue(score(s, 40)["all_time_low_lost"])
        self.assertTrue(score(s, 40)["first_sale"])
        self.assertIsNone(score(s, 60))
        self.assertIsNone(score(s, 10, 74))

    def test_price_cap_changes_if_shipping_differs(self):
        # The lower historical unit price may still have had a higher delivered total.
        rows = [(20, 80), (40, 70)]
        shipping = {20: 0, 40: 20}
        self.assertTrue(any(p + shipping[t] <= 80 for t, p in rows))
        self.assertFalse(any(p + shipping[t] <= 80 for t, p in history.compress(rows)))

    def test_recorded_evidence_and_history_horizon(self):
        s = observe([100, 70, 100, 80])
        row = history.panel()
        history.record(row, s, 29, 100, 41)
        self.assertEqual(row["caps"]["20"]["proof_live"], 0)
        history.verify_panel(row, 12, 1)
        distant = history.panel()
        history.record(distant, s, 10, 100, 31 * history.DAY)
        self.assertEqual(distant["caps"]["20"]["thirty_wrong"], 1)
        history.verify_panel(distant, 31 * history.DAY - 10, 1)

    def test_bad_source_and_order(self):
        with self.assertRaises(ValueError):
            observe([0])
        with self.assertRaises(ValueError):
            observe([101])
        with self.assertRaises(ValueError):
            observe([100]).read(10, 90, 100)
        with self.assertRaises(ValueError):
            history.compress([(2, 4), (2, 3)])

    def test_every_small_history_against_slow_reference(self):
        cases = 0
        for length in range(7):
            for values in product((70, 80, 90), repeat=length):
                rows = list(enumerate(values, start=1))
                slim = history.compress(rows)
                self.assertEqual(
                    slim, [(t, p) for t, p in rows if all(x > p for _, x in rows[t:])]
                )
                for threshold in range(length + 1):
                    for cap in (69, 70, 79, 80, 89, 90):
                        full = any(t > threshold and p <= cap for t, p in rows)
                        self.assertEqual(
                            full, any(t > threshold and p <= cap for t, p in slim)
                        )
                        cases += 1
        self.assertEqual(cases, 42648)

    def test_ties_and_exact_serialization(self):
        self.assertEqual(history.compress([(12, 1), (13, 2), (14, 1)]), [(14, 1)])
        for rows in ([], [(1234567890, 99)], [(1, 2), (15, 45)]):
            self.assertEqual(
                history.size(rows),
                len(json.dumps(rows, separators=(",", ":")).encode()) + 1,
            )

    def test_saved_report_consistency(self):
        report = json.loads(history.OUT.read_bytes())
        history.verify(report)
        for path in (
            ("totals", "closed"),
            ("lengths", "2"),
            ("caps", "20", "suffix_wrong"),
            ("caps", "20", "overblocked"),
        ):
            data = json.loads(history.OUT.read_bytes())
            part = data["mx"]["panels"]["14"]["28"]
            for x in path[:-1]:
                part = part[x]
            part[path[-1]] += 1
            with self.assertRaises(ValueError):
                history.verify(data)


if __name__ == "__main__":
    unittest.main()
