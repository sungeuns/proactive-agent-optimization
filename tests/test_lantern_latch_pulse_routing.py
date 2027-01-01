"""Independent checks of private hint cost, overlap and correlated loss."""

import unittest
from unittest.mock import patch

from optional import lantern_latch_pulse_routing as r


def stream(values, size=10):
    yield from [{} for _ in range(20)]
    for price in values:
        yield {17: dict.fromkeys(range(size), price)}


def simultaneous():
    # Small drop still above the cap. Cross exactly, leave, return on outage day.
    return stream([100, 99, 95, 100, 95, 94, 94, 94, 94, 94])


class PrivateRouting(unittest.TestCase):
    def test_same_items_and_opportunities_across_widths(self):
        data = r.analyze("month", simultaneous())
        r.check_panel(data)
        info = data["input"]
        self.assertEqual(info["export_rows"], 100)
        self.assertEqual(info["comparisons"], 90)
        self.assertEqual(info["catalog_drops"], 40)
        self.assertEqual(info["entries"], 20)
        for width, row in data["widths"].items():
            size = int(width)
            watches = 10 // size
            self.assertEqual(row["watches"], watches)
            self.assertEqual(row["with_entry"], 2 * watches)
            self.assertEqual(row["simultaneous"], 2 * watches if size > 1 else 0)
            arms = row["cases"]["perfect"]
            self.assertEqual(arms["watched_drop"]["irrelevant"], 2 * watches)
            self.assertEqual(arms["crossing"]["cap_checks"], 40)
            self.assertEqual(arms["crossing"]["items_checked"], 20)
            self.assertEqual(arms["two_copies"]["attempts"], 4 * watches)
            self.assertEqual(arms["two_copies"]["duplicates"], 2 * watches)
            for arm in arms.values():
                self.assertEqual(arm["useful"], 2 * watches)
                self.assertEqual(arm["timely"], 20)

    def test_shared_outage_loses_both_copies(self):
        data = r.analyze("month", simultaneous())
        arms = data["widths"]["10"]["cases"]["outage25"]
        for arm in arms.values():
            self.assertEqual(arm["timely"], 10)
            self.assertEqual(arm["missed"], 10)
        self.assertEqual(arms["crossing"]["lost"], 1)
        self.assertEqual(arms["two_copies"]["lost"], 2)

    def test_unwatched_item_still_counts_toward_broadcast(self):
        values = list(stream([100] * 10, 11))
        excluded = max(range(11), key=lambda k: r.fingerprint("sku", "month", 17, k))
        values[-1][17][excluded] = 90
        data = r.analyze("month", values)
        r.check_panel(data)
        self.assertEqual(data["input"]["export_rows"], 110)
        self.assertEqual(data["input"]["watched_drops"], 0)
        for row in data["widths"].values():
            arms = row["cases"]["perfect"]
            self.assertEqual(arms["broadcast"]["irrelevant"], row["watches"])
            for arm in ("watched_drop", "crossing", "two_copies"):
                self.assertEqual(arms[arm]["attempts"], 0)

    def test_first_attempt_loss_is_paired_and_second_copy_can_rescue(self):
        with patch.object(r, "lost", side_effect=lambda *args: args[-1] == 1):
            data = r.analyze("month", simultaneous())
        r.check_panel(data)
        for row in data["widths"].values():
            for name, arm in row["cases"]["independent10"].items():
                rescued = name == "two_copies"
                self.assertEqual(arm["timely"], 20 if rescued else 0)
                self.assertEqual(arm["duplicates"], 0)

    def test_one_missing_price_excludes_item_and_small_shop(self):
        books = list(simultaneous())
        del books[23][17][0]
        info, shops = r.collect(books)
        self.assertEqual((info["enrollment_items"], info["complete_items"]), (10, 9))
        self.assertFalse(shops)

    def test_no_price_movements_still_require_all_exports(self):
        data = r.analyze("month", stream([100] * 10))
        r.check_panel(data)
        self.assertEqual(data["input"]["unchanged_exports"], 9)
        self.assertEqual(data["input"]["comparisons"], 90)
        for row in data["widths"].values():
            self.assertEqual(row["with_catalog_drop"], 0)
            self.assertEqual(row["entries"], 0)

    def test_read_pinned_aggregate_without_caches(self):
        doc = r.read()
        data = doc["pooled"]
        self.assertEqual(data["input"]["entries"], 15347)
        arms = data["widths"]["1"]["cases"]["independent10"]
        self.assertEqual(arms["broadcast"]["attempts"], 269570)
        self.assertEqual(arms["two_copies"]["missed"], 160)
        arms["two_copies"]["missed"] += 1
        with self.assertRaises(ValueError):
            r.check_panel(data)
        with self.assertRaises(ValueError):
            r.validate(doc)

    def test_changed_digest_or_plan_rejected(self):
        for key in ("PIN", "PLAN_SHA"):
            with patch.object(r, key, "0" * 64), self.assertRaises(ValueError):
                r.read()
