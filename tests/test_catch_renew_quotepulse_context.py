"""Local artifact checks. Never start a store from the test suite."""

import unittest

from optional import catch_renew_quotepulse_context as q


class CartScope(unittest.TestCase):
    def test_boundary_and_reverse_sessions(self):
        doc = q.frozen()
        self.assertEqual(doc["summary"]["couponRemoved"], 12)
        self.assertEqual(doc["summary"]["sameQuantityDifferent"], 8)
        for shop in doc["shops"]:
            for trial in shop["trials"]:
                total = [p["read"]["total"] for p in trial["coupon"]]
                floor = trial["floor"]
                self.assertEqual(total[1], 279000 if floor <= 289000 else 289000)
                self.assertEqual(total[3], 279000 if floor == 0 else 289000)
                self.assertEqual(
                    [p["read"]["total"] for p in trial["guest"]],
                    [385000, 289000, 193000, 289000],
                )

    def test_primary_counts_and_adjacent_limits(self):
        scores = q.frozen()["summary"]["scores"]
        for label in ("279000", "279001"):
            t = scores[label]
            self.assertEqual(t["shareGuest"]["miss"], 16)
            self.assertEqual(t["shareCoupon"]["falseAllow"], 16)
            self.assertEqual(t["hold"]["held"], 32)
            self.assertEqual(t["revalidate"]["correct"], 64)
        for label in ("278999", "289000"):
            for lane in ("shareGuest", "shareCoupon"):
                self.assertEqual(scores[label][lane]["correct"], 64)

    def test_error_may_disappear_from_get(self):
        trial = next(
            x for x in q.frozen()["shops"][0]["trials"] if x["floor"] == 289000
        )
        drop = trial["coupon"][2]
        self.assertEqual(
            drop["immediate"]["errors"], ["woocommerce_rest_cart_coupon_error"]
        )
        self.assertEqual(drop["read"]["errors"], [])
        self.assertFalse(drop["read"]["active"])

    def test_modified_cart_is_detected(self):
        records = q.frozen()["shops"]
        records[0]["trials"][0]["guest"][0]["read"]["total"] -= 1
        with self.assertRaises(ValueError):
            q.analyze(records)
