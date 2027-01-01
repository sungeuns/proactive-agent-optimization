"""Counterexamples and checks for attribution of changes in dated retail notices."""

import unittest
from collections import Counter
from copy import deepcopy

from optional import catch_renew_history as lab
from optional.catch_renew_history import Offer


class Comparisons(unittest.TestCase):
    def test_same_number_with_changed_dates_is_not_a_first_number(self):
        calls, records = lab.compare(
            [10, 11, 12],
            [Offer(10, "a", 1, 17), Offer(10, "a", 11, 17), Offer(10, "a", 11, 21)],
        )
        self.assertEqual(calls, {"all": 2, "expiry": 0, "combined": 0, "change": 0})
        a, b = [s for _, s in records]
        self.assertEqual((a.previous_number, b.previous_number), ("same", "same"))
        self.assertTrue(a.same_as_base and b.same_as_checked)
        self.assertEqual((a.previous_end_change, b.previous_end_change), (0, 1))
        self.assertEqual((a.previous_start_change, b.previous_start_change), (1, 0))

    def test_different_numbers_with_the_same_price_and_window_count_once(self):
        _, records = lab.compare(
            [10, 11, 12],
            [Offer(10, "a", 1, 17), Offer(10, "b", 11, 17), Offer(10, "c", 11, 17)],
        )
        [(offer, signal)] = records
        self.assertEqual((offer.number, signal.previous_number), ("b", "first"))
        self.assertTrue(signal.multiple_numbers)

    def test_old_number_can_return_after_an_overpriced_item_and_gaps(self):
        calls, records = lab.compare(
            [10, 11, 13, 14, 16, 18],
            [
                Offer(10, "a", 1, 11),
                Offer(11, "b", 2, 17),
                -1,
                -2,
                -3,
                Offer(10, "a", 16, 24),
            ],
        )
        [(_, s)] = records
        self.assertEqual((s.day, s.observed_delay, s.calendar_gap), (8, 2, 3))
        self.assertEqual((s.missing_store, s.missing_item, s.ambiguous), (1, 1, 1))
        self.assertTrue(s.equal_base and s.previous_over and s.expiry_found)
        self.assertFalse(s.previous_was_checked_number)
        self.assertEqual((s.previous_number, s.previous_price), ("returned", -1))
        self.assertEqual((s.new_start_minus_end, s.first_minus_end), (-1, 1))
        self.assertEqual(calls, {"all": 1, "expiry": 1, "combined": 1, "change": 1})

    def test_a_revised_end_can_be_unobserved_by_the_policy(self):
        calls, records = lab.compare(
            [10, 11, 13],
            [Offer(10, "a", 10, 17), Offer(10, "a", 10, 12), Offer(10, "b", 13, 17)],
        )
        [(_, s)] = records
        self.assertEqual((s.first_minus_checked_end, s.first_minus_end), (-4, 1))
        self.assertTrue(s.previous_was_checked_start and s.previous_was_checked_number)
        self.assertFalse(s.expiry_found or s.change_found or s.combined_found)
        self.assertEqual(calls, {"all": 2, "expiry": 0, "combined": 0, "change": 0})

    def test_discovery_after_the_first_observation_is_credited(self):
        calls, records = lab.compare(
            [10, 11, 12, 13],
            [Offer(10, "a", 1, 13), Offer(10, "b", 11, 21), -1, Offer(10, "b", 11, 21)],
        )
        [(_, s)] = records
        self.assertEqual((s.day, s.first_minus_checked_end), (1, -2))
        self.assertTrue(s.expiry_found and s.change_found and s.combined_found)
        self.assertEqual(calls, {"all": 2, "expiry": 1, "combined": 1, "change": 1})

    def test_isolate_chains_and_group_across_branches(self):
        def dims(chain="A", branch=2, sku=10, cost=50, end=27):
            return lab.dimensions(
                lab.Event("x", (chain, branch, sku), Offer(cost, "id", 2, end), None)
            )

        ref = dims()
        for field, key in ref.items():
            self.assertNotEqual(key, dims(chain="B")[field])
        self.assertEqual(ref["product_offer"], dims(branch=1)["product_offer"])
        self.assertNotEqual(ref["product_offer"], dims(cost=60)["product_offer"])
        self.assertNotEqual(ref["product_offer"], dims(sku=11)["product_offer"])
        self.assertEqual(ref["campaign"], dims(sku=11)["campaign"])
        self.assertNotEqual(ref["campaign"], dims(end=20)["campaign"])
        self.assertEqual(ref["number"], dims(end=20)["number"])


class PinnedSample(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = lab.json.loads(lab.FILE.read_bytes())
        cls.scores = lab.verify(cls.doc)

    def test_metrics_reproduce_preceding_study(self):
        totals = Counter()
        for block in self.doc["checks"].values():
            totals.update(block)
        self.assertEqual(
            totals, {"all": 98290, "expiry": 715, "change": 7848, "combined": 7882}
        )
        ev = self.scores["all"]["events"]
        self.assertEqual((ev["targets"], ev["same_price_base"]), (755, 508))
        self.assertEqual(
            (ev["found_expiry"], ev["found_change"], ev["found_combined"]),
            (701, 667, 701),
        )
        self.assertEqual(
            (ev["first_id"], ev["same_id_prev"], ev["returned_id"]), (755, 0, 0)
        )
        self.assertEqual(ev["multiple_numbers"], 0)
        self.assertEqual(
            self.scores["all"]["by_prior_id"]["price"],
            {"first_down": 248, "first_same": 507},
        )

    def test_missing_cases_are_clustered(self):
        rows = list(lab.rows(self.doc, "missed"))
        self.assertEqual(
            [(k, s.day, n) for k, s, n in rows], [("netiv", 12, 30), ("netiv", 13, 24)]
        )
        self.assertEqual(
            [
                (s.calendar_gap, s.first_minus_end, s.first_minus_checked_end)
                for _, s, _ in rows
            ],
            [(1, 1, -6), (0, -5, -5)],
        )
        self.assertTrue(all(s.equal_base and s.previous_price == 0 for _, s, _ in rows))
        self.assertTrue(
            all(
                s.previous_was_checked_number and s.previous_was_checked_start
                for _, s, _ in rows
            )
        )
        for tag, expected in (("all", (177, 228, 80)), ("missed", (36, 19, 4))):
            self.assertEqual(
                tuple(
                    self.scores[tag]["groups"][f]["distinct"]
                    for f in ("branch", "product_offer", "campaign")
                ),
                expected,
            )
        self.assertEqual(
            self.doc["concentration"]["missed"]["campaign"],
            [[3, 1], [7, 1], [21, 1], [23, 1]],
        )

    def test_changed_measurement_or_grouping_is_rejected(self):
        for field in ("counts", "concentration", "checks", "credit"):
            doc = deepcopy(self.doc)
            if field == "counts":
                doc[field][0][-1] += 1
            elif field == "concentration":
                doc[field]["missed"]["campaign"] = [[54, 1]]
            elif field == "checks":
                doc[field]["good_nov"]["all"] += 1
            else:
                doc[field]["license"] = "unknown"
            with self.assertRaises(ValueError):
                lab.verify(doc)


if __name__ == "__main__":
    unittest.main()
