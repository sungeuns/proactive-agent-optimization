"""Evidence boundaries for local carts and multi-status responses."""

import unittest

from optional import catch_renew_finishline_native as lab


def find(doc, arm="reset", scene=0):
    rows = doc["runs"][0]["scenes"][scene]["arms"]
    return next(r for r in rows if r["arm"] == arm)


class CartTrial(unittest.TestCase):
    def setUp(self):
        self.fixture = lab.read()

    def rejects(self):
        with self.assertRaises(ValueError):
            lab.audit(self.fixture)

    def test_measurements(self):
        summary = lab.audit(self.fixture)
        self.assertEqual(summary["under_cap"], 40)
        self.assertEqual(summary["stock_rejections"], 8)
        self.assertEqual(summary["plain_total"], [8, 0])
        self.assertEqual(summary["plain_difference"], [40, 44])
        for key, r in summary["arms"].items():
            self.assertEqual(r["exact"], 20 if key == "plain" else 96)
            self.assertLessEqual(r["first_ms"], r["all_ms"])
            self.assertEqual(r["in_time"], sorted(r["in_time"]))
        self.assertEqual(summary["arms"]["split"]["under_cap_in_time"], [39, 40, 40])
        self.assertEqual(summary["arms"]["serial"]["in_time"], [12, 24, 56])

    def test_no_difference_in_batch_envelope_on_error(self):
        result = find(self.fixture, scene=4)["parts"][0][2]
        self.assertEqual(result["outer"], 207)
        self.assertEqual(result["rows"][4]["error"], lab.HELD)
        self.assertEqual(result["rows"][14]["error"], lab.OUT)
        result["rows"][4]["error"] = lab.OUT
        self.rejects()

    def test_out_of_scope_cart(self):
        find(self.fixture)["parts"][0][2]["rows"][0]["zone"] = "63122"
        self.rejects()

    def test_unacknowledged_delete(self):
        find(self.fixture, "split")["parts"][1][2]["rows"][3]["cleared"] = False
        self.rejects()

    def test_changed_fee(self):
        find(self.fixture, "loop", 2)["parts"][0][2]["rows"][2]["costs"] = [
            96000,
            4000,
            0,
            100000,
        ]
        self.rejects()

    def test_changed_quantity(self):
        find(self.fixture)["parts"][0][2]["rows"][0]["items"][0][2] = True
        self.rejects()

    def test_missing_result(self):
        find(self.fixture)["parts"][0][2]["rows"].pop()
        self.rejects()

    def test_duplicate_part(self):
        parts = find(self.fixture, "split")["parts"]
        parts[1] = parts[0]
        self.rejects()

    def test_case_order(self):
        self.fixture["runs"][1]["scenes"].reverse()
        self.rejects()

    def test_timing(self):
        case = find(self.fixture, "two")
        case["parts"][1][1] = case["stop"] + 1
        self.rejects()

    def test_cleanup(self):
        self.fixture["runs"][1]["end"][2] = 1
        self.rejects()


if __name__ == "__main__":
    unittest.main()
