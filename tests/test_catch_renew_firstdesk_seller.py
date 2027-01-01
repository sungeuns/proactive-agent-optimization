"""Native WooCommerce checks. No PHP, temporary database or network required."""

import unittest

from optional import catch_renew_firstdesk_seller as study


class Seller(unittest.TestCase):
    def test_counters(self):
        data = study.check()
        self.assertEqual(data["orders"], 0)
        for campaign in data["combinations"].values():
            self.assertEqual(campaign["100"]["onePage"], 90)
            for size in ("3", "5", "6"):
                item = campaign[size]
                self.assertGreater(item["wrong"], 0)
                self.assertGreater(item["wrongSorted"], 0)
                self.assertGreaterEqual(item["wrongSorted"], item["wrongAfterHead"])
                self.assertEqual(item["rereadPrefixWrong"], 0)
                self.assertGreaterEqual(item["pages"], item["visits"] * 2)
                self.assertGreaterEqual(
                    item["headRetryGET"], item["pages"] + item["visits"]
                )

    def test_observed(self):
        a, b, c, d = study.check()["measuredWritesBetweenPages"]
        self.assertEqual([r["wrong"] for r in (a, b, c, d)], [1, 1, 1, 1])
        self.assertEqual([r["unsorted"] for r in (a, b, c, d)], [0, 1, 0, 0])
        self.assertEqual([r["wrongAfterHead"] for r in (a, b, c, d)], [0, 0, 1, 0])
        self.assertEqual(c["headChanged"], 0)
        self.assertEqual(a["missed"], 1)
        self.assertEqual(a["excess"], 1)

    def test_changed_total_detected(self):
        versions = study.frozen()["stores"][0]["patterns"]["stock"]
        versions[3]["pages"]["3"][2][4] += 1
        with self.assertRaises(ValueError):
            study.states(versions, "stock", list(range(10)), 0)

    def test_not_all_gaps_are_restock(self):
        data = study.frozen()["stores"][0]["controls"]
        data["held"]["cart"][5][0][-1] = []
        with self.assertRaises(ValueError):
            study.witness(data)

    def test_public_price_does_not_imply_fee(self):
        data = study.frozen()["stores"][0]["controls"]
        self.assertEqual(data["initial"]["page"][6], data["fee"]["page"][6])
        self.assertNotEqual(data["initial"]["cart"][5], data["fee"]["cart"][5])
        data["fee"]["cart"][5] = data["initial"]["cart"][5]
        with self.assertRaises(ValueError):
            study.witness(data)

    def test_deadline_must_precede_post_read(self):
        data = study.frozen()["stores"][0]["controls"]
        data["late"]["page"][0] = data["short"]["commit"]["until"] - 1
        with self.assertRaises(ValueError):
            study.witness(data)

    def test_body_disagreement_detected(self):
        data = study.frozen()["stores"][0]["controls"]
        data["fee"]["page"][6] = "a" * 64
        with self.assertRaises(ValueError):
            study.witness(data)

    def test_two_replicas(self):
        data = study.frozen()
        data["stores"][1]["version"]["woocommerce"] = "0"
        with self.assertRaises(ValueError):
            study.summarize(data)

    def test_native_include_and_empty(self):
        data = study.wide_frozen()
        calls = study.probes(data)
        self.assertEqual(
            [rec[:2] for rec in calls], [[1, 1], [100, 1], [0, 1], [205, 6], [205, 6]]
        )
        data["probes"][2][1][0][4] = 1
        with self.assertRaises(ValueError):
            study.probes(data)

    def test_double_read_not_atomic(self):
        data = study.wide_frozen()
        counts = study.challenges(data)
        self.assertEqual(counts["once"]["refused"], 8)
        self.assertEqual(counts["twice"]["acceptedWrong"], 7)
        data["trials"][1]["outcome"] = None
        with self.assertRaises(ValueError):
            study.challenges(data)

    def test_same_length_wrong_id(self):
        data = study.wide_frozen()
        data["trials"][0]["reads"][2][7][0][0] -= 1
        with self.assertRaises(ValueError):
            study.challenges(data)

    def test_switched_price_timing(self):
        data = study.wide_frozen()
        data["trials"][-1]["edits"][1][0] += 1
        with self.assertRaises(ValueError):
            study.challenges(data)
