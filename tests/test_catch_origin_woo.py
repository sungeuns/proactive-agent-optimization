import json
import unittest

from optional import catch_origin_woo as origin


def load():
    return json.loads(origin.FILE.read_bytes())


class CouponOrigin(unittest.TestCase):
    def test_real_coupon_records_and_baskets(self):
        data = load()
        stats = origin.verify(data)
        self.assertEqual(
            (stats["records"], stats["products"], stats["steps"], stats["baskets"]),
            (7, 100, 14, 1400),
        )
        self.assertEqual(stats["no_coupon_eligible"], 0)
        self.assertEqual(stats["exception_records"], 2)
        self.assertEqual(
            stats["by_step"]["remove"], {"listed": 99, "applied": 99, "eligible": 99}
        )
        for step in ("draft", "minimum", "expired"):
            self.assertEqual(stats["by_step"][step]["applied"], 0)
        for step in ("fee", "over"):
            self.assertEqual(
                stats["by_step"][step], {"listed": 100, "applied": 100, "eligible": 0}
            )
        rows = {row["op"]: row["coupon"] for row in data["rows"]}
        for step in ("draft", "resume", "extend", "adjust", "rename"):
            self.assertEqual(rows[step]["id"], rows["init"]["id"])
        self.assertNotEqual(rows["rename"]["id"], rows["clone"]["id"])
        self.assertNotEqual(rows["clone"]["id"], rows["recreate"]["id"])
        for field in ("code", "amount", "until", "links"):
            self.assertEqual(rows["clone"][field], rows["recreate"][field])

    def test_duplicate_suppression_and_first_eligible_item(self):
        rows = load()["rows"]
        for row in rows:
            row["coupon"].pop("review")
        main = origin.score(rows, "native", origin.wanted_main)
        self.assertEqual(
            main,
            {
                "known": 300,
                "hits": 300,
                "miss": 0,
                "old": 0,
                "checks": 600,
                "rejected": 100,
                "over": 200,
            },
        )
        self.assertEqual(
            origin.score(rows, "screened", origin.wanted_main),
            {**main, "checks": 500, "rejected": 0},
        )
        self.assertEqual(
            origin.score(rows[:-4], "native", origin.wanted_main)["hits"], 299
        )
        self.assertEqual(origin.score(rows, "code", origin.wanted_main)["hits"], 100)
        self.assertEqual(origin.score(rows, "terms", origin.wanted_main)["old"], 300)

    def test_same_snapshots_different_intents(self):
        pairs = origin.verify(load())["pairs"]
        self.assertEqual(pairs["reuse"]["exception"]["native"]["miss"], 100)
        self.assertEqual(pairs["reuse"]["exception"]["assisted"]["hits"], 100)
        self.assertEqual(pairs["migration"]["exception"]["native"]["old"], 100)
        self.assertEqual(pairs["migration"]["exception"]["assisted"]["old"], 0)
        self.assertEqual(pairs["reuse"]["wrong"]["assisted"]["old"], 100)
        self.assertEqual(pairs["migration"]["wrong"]["assisted"]["miss"], 100)

    def test_review_is_bound_to_transition(self):
        coupons = {row["op"]: row["coupon"] for row in load()["rows"]}
        self.assertEqual(
            origin.resolve(coupons["rename"], coupons["clone"]), coupons["rename"]["id"]
        )
        with self.assertRaises(ValueError):
            origin.resolve(coupons["recreate"], coupons["clone"])

    def test_tampering_cannot_preserve_scores(self):
        for fault in (
            "alias",
            "removed",
            "basket",
            "expires",
            "sku",
            "orders",
            "sessions",
            "source",
            "review",
        ):
            with self.subTest(fault=fault), self.assertRaises(ValueError):
                data = load()
                rows = {row["op"]: row for row in data["rows"]}
                if fault == "alias":
                    rows["recreate"]["coupon"]["id"] = rows["clone"]["coupon"]["id"]
                elif fault == "removed":
                    rows["recreate"]["saved"]["removed"] = None
                elif fault == "basket":
                    rows["fee"]["carts"][50]["total"] = 99000
                elif fault == "expires":
                    rows["expired"]["coupon"]["until"] += 86400
                elif fault == "sku":
                    rows["extend"]["coupon"]["links"][0][1] = "OW-ORIGIN-01"
                elif fault == "orders":
                    data["before"]["orders"] = data["after"]["orders"] = 1
                elif fault == "sessions":
                    data["after"]["sessions"] += 1
                elif fault == "review":
                    rows["clone"]["coupon"]["review"]["action"] = "new"
                else:
                    data["sources"]["php"] = "synthetic"
                origin.verify(data)
