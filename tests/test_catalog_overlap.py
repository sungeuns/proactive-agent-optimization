"""Offline overlap logic on fictional buyers and frozen aggregate assertions."""

import json
import unittest
from collections import Counter
from datetime import datetime, timedelta
from math import comb, fsum

from optional import catalog_overlap as lab

START = datetime(2011, 7, 1)  # noqa: DTZ001 — fictional workbook wall time


def line(invoice, day, sku="90000", customer=2):
    return invoice, sku, "", 1, START + timedelta(days=day), 10, customer, "X"


class CatalogGroups(unittest.TestCase):
    def test_training_does_not_peek_at_future_or_count_repeat_orders_as_new_buyers(
        self,
    ):
        counts, train, purchases = lab.select(
            [
                line("1", -1),
                line("1", -1),
                line("2", -1),
                line("3", -1, customer=3),
                line("4", -1, sku="10000"),
                line("C5", -1, sku="30000"),
                line("5", 0, sku="10000", customer=9),
                line("5", 0, sku="10101", customer=9),
                line("6", 0, sku="10101", customer=8),
                line("7", 0, customer=None),
                line("8", lab.DAYS, customer=8),
            ]
        )
        self.assertEqual(train, {"90000": 2, "10000": 1})
        self.assertEqual(counts["known_train"], 4)
        self.assertEqual(counts["new_codes"], 1)
        self.assertEqual(counts["new_code_lines"], 2)
        self.assertEqual(counts["anonymous_test"], 1)
        self.assertEqual(counts["after"], 1)
        self.assertEqual([r[4] for r in purchases if r[0] >= 0], [True, False, True])
        order = lab.partition(train, "code100", width=1)
        popular = lab.partition(train, "popular100", width=1)
        self.assertEqual(order("10000"), 0)
        self.assertEqual(popular("90000"), 0)
        self.assertNotEqual(popular("10101"), popular("10102"))
        self.assertNotEqual(popular("10101"), popular("90000"))

    def test_buyer_not_invoice_and_never_merge_across_country(self):
        events = [
            (0, "X", 0, 1),
            (0, "X", 0, 1),
            (0, "Y", 0, 2),
            (0, "X", 1, 3),
            (1, "X", 0, 4),
        ]
        minute = lab.fixed(events, 1)
        self.assertEqual(
            (minute["memberships"], minute["groups"], minute["max"]), (4, 4, 1)
        )
        hour = lab.fixed(events, 60)
        self.assertEqual((hour["memberships"], hour["groups"], hour["max"]), (4, 3, 2))
        sizes = lab.stats(Counter({1: 3, 27: 1, 28: 1, 38: 2, 100: 1}))
        self.assertEqual(sizes["at_least"]["28"], {"groups": 4, "memberships": 204})
        self.assertEqual(sizes["at_least"]["38"]["memberships"], 176)
        self.assertEqual(sizes["at_least"]["100"]["groups"], 1)

    def test_hypothetical_active_users_exclude_same_day_and_expired(self):
        events = [
            (-2881, "X", 0, 5),
            (-2880, "X", 0, 1),
            (-1, "X", 0, 1),
            (0, "X", 0, 2),
            (1440, "X", 0, 3),
        ]
        first = lab.standing(events, 2, days=1)
        self.assertEqual(first["memberships"], 1)
        second = lab.standing(events, 2, days=2)
        self.assertEqual(
            (second["memberships"], second["groups"], second["max"]), (3, 2, 2)
        )
        self.assertEqual(second["expected_factor"]["p100_slots1"], 1.5)

    def test_phase_sensitivity(self):
        pair = Counter({2: 1})
        self.assertEqual(lab.occupancy(pair, 100, 1), 2)
        self.assertEqual(lab.occupancy(pair, 100, 2), round(2 / 1.5, 4))
        self.assertEqual(lab.occupancy(pair, 50, 1), round(1 / 0.75, 4))
        self.assertEqual(lab.occupancy(Counter({1: 200}), 10, 12), 1)

    def test_future_arrivals_cannot_change_old_pages(self):
        train = {"10000": 3}
        prefix = [(0, "X", 1, "90000", True), (1, "X", 1, "80000", False)]
        later = [(2, "X", 1, "90000", True), (3, "X", 2, "20000", False)]
        early = lab.partition(train, "append100", width=2, events=prefix)
        full = lab.partition(train, "append100", width=2, events=later + prefix)
        self.assertEqual(
            [full(k) for k in ("10000", "90000", "80000", "20000")], [0, 0, 1, 1]
        )
        for sku in ("10000", "90000", "80000"):
            self.assertEqual(early(sku), full(sku))

    def test_threshold_tail_matches_binomial_symmetry(self):
        # An odd number of fair coin tosses yields a majority half the time.
        for k in (28, 38, 100):
            hist = Counter({2 * k - 1: 3})
            self.assertEqual(lab.expected_large_groups(hist, 50, 1)[str(k)], 1.5)
            self.assertEqual(lab.expected_large_groups(hist, 100, 2)[str(k)], 3)
            self.assertEqual(
                lab.expected_large_groups(Counter({k: 2}), 100, 1)[str(k)], 2
            )

    def test_sparse_intent_tail_matches_exact_coefficients(self):
        n = 1209
        # With one chance in 120 per slot, use integer coefficients to check
        # the rare-event probability independently of the recurrence.
        denominator = 120**n
        terms = [comb(n, i) * 119 ** (n - i) / denominator for i in range(28, n + 1)]
        expected = round(12 * fsum(terms), 6)
        self.assertGreater(expected, 0)
        self.assertEqual(lab.expected_large_groups({n: 1}, 10, 12)["28"], expected)

    def test_checked_in_totals_and_groups(self):
        data = json.loads(lab.REPORT.read_text())
        counts = data["counts"]
        self.assertEqual((counts["rows"], counts["invoice_sku"]), (541909, 517256))
        self.assertEqual(
            counts["invoice_sku"],
            sum(
                counts[k]
                for k in (
                    "after",
                    "anonymous_test",
                    "anonymous_train",
                    "known_train",
                    "known_test",
                )
            ),
        )
        self.assertEqual(
            (counts["known_test"], counts["test_customers"]), (201328, 3274)
        )
        methods = data["methods"]
        self.assertEqual(
            [
                methods[k]["all"]["fixed"]["hour"]["max"]
                for k in ("sku", "popular100", "country")
            ],
            [8, 19, 21],
        )
        # A few invoices straddle multiple minutes in the workbook.
        self.assertEqual(
            methods["country"]["all"]["prior_days"],
            methods["country"]["first"]["prior_days"],
        )
        self.assertEqual(
            methods["popular100"]["all"]["prior_days"]["28"]["memberships"], 2265966
        )
        for method in [*methods.values(), data["uk_first_popularity_page"]]:
            for panel in method.values():
                for group in panel["prior_days"].values():
                    self.assertEqual(
                        group["expected_factor"]["p100_slots1"], group["factor"]
                    )
                    for k, sums in group["at_least"].items():
                        self.assertGreaterEqual(
                            sums["memberships"], int(k) * sums["groups"]
                        )
                        self.assertEqual(
                            group["expected_groups_at_least"]["p100_slots1"][k],
                            sums["groups"],
                        )
                    self.assertLessEqual(
                        group["expected_factor"]["p10_slots12"], group["factor"]
                    )


if __name__ == "__main__":
    unittest.main()
