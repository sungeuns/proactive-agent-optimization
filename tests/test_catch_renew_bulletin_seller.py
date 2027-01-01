"""Exercise privacy, projection, and time boundaries against a saved Woo run."""

import json
import unittest

from optional import catch_renew_bulletin_seller as lab


class SellerEvidence(unittest.TestCase):
    def setUp(self):
        self.doc = json.loads(lab.TRACE.read_bytes())
        self.events = self.doc["events"]

    def change(self, obj, key, value):
        original = obj[key]
        try:
            obj[key] = value
            with self.assertRaises(ValueError):
                lab.verify(self.doc)
        finally:
            obj[key] = original

    def catalog(self, name):
        return self.events[name]["catalog"]["body"]

    def bulletin(self, name):
        return self.events[name]["bulletin"]["body"]

    def test_locked_inputs_and_provenance(self):
        checked = lab.check()
        self.assertEqual(checked["pairedCases"], 62)
        self.assertEqual(checked["requests"], 124)
        self.change(self.doc["activation"], "digest", "0" * 64)
        self.change(self.events["bInstead"]["input"], "set", [])
        self.change(self.events["query"]["bulletin"], "cache", "public")
        self.change(self.events["normal"]["catalog"], "customerTableQueries", 1)

    def test_allowlist(self):
        for label in (
            "unset",
            "empty",
            "bool",
            "list",
            "text",
            "duplicate",
            "negative",
            "zero",
            "upper",
            "over",
        ):
            with self.subTest(label=label):
                self.assertEqual(self.catalog(label)["items"], [])
                self.change(self.bulletin(label), "next", self.doc["future"])
        self.assertEqual(len(self.catalog("limit")["items"]), 4)
        self.assertEqual(len(self.catalog("query")["items"]), 1)
        self.change(self.catalog("query"), "items", self.catalog("limit")["items"])

    def test_comparable_future_plans(self):
        for route in (self.catalog, self.bulletin):
            plans = []
            for name in ("aOnly", "aRevised", "bInstead"):
                row = route(name).copy()
                row.pop("at")
                plans.append(row)
            self.assertEqual(plans[0], plans[1])
            self.assertEqual(plans[0], plans[2])
            self.assertEqual(plans[0]["next"], self.doc["future"])
        self.change(self.catalog("aRevised")["items"][0], 6, 75123)
        self.change(self.catalog("bInstead")["items"][1], 7, self.doc["future"])
        self.change(self.bulletin("aOnly"), "items", self.catalog("aOnly")["items"][:1])

    def test_hidden_products_never_set_next(self):
        for route in (self.catalog, self.bulletin):
            early = self.doc["future"] - 600
            self.assertEqual(route("two")["next"], early)
            for key in (
                "twoDraft",
                "twoPrivate",
                "twoHidden",
                "twoPassword",
                "twoUnscheduled",
                "twoExcludingFirst",
            ):
                self.assertEqual(route(key)["next"], self.doc["future"])
                self.change(route(key), "next", early)
            self.assertIsNone(route("twoCancel")["next"])

    def test_late_sale_job(self):
        self.assertEqual(self.events["first"]["price"], [120000, 95000])
        self.assertEqual(len(self.bulletin("last")["items"]), 1)
        self.assertEqual(self.bulletin("edge")["items"], [])
        self.assertEqual(self.catalog("edge")["items"][0][3], 95000)
        self.assertEqual(self.catalog("lag")["items"][0][3], 120000)
        self.change(self.catalog("edge")["items"][0], 8, self.doc["end"])
        self.change(self.events["lag"], "price", [120000, 95000])
        self.change(self.events["last"]["bulletin"], "done", self.doc["end"] * 1000)

    def test_shipping_and_filters(self):
        row = self.bulletin("feeRaise")["items"]
        self.assertEqual([p[4] for p in row], [5001, 0])
        for label in (
            "formula",
            "free",
            "fractional",
            "feeClass",
            "shippingFilter",
            "shipOff",
        ):
            self.assertEqual([r[1] for r in self.bulletin(label)["items"]], ["BU-003"])
            self.assertIsNone(self.bulletin(label)["next"])
            self.change(self.catalog(label), "items", self.catalog("eligible")["items"])
        for label in ("tax", "coupons", "fees", "priceFilter", "currency"):
            self.change(self.bulletin(label), "items", row)
        self.change(self.bulletin("out")["items"][0], 5, True)
        self.change(self.bulletin("restore")["items"][0], 5, 1)

    def test_cut_and_ties(self):
        for n in (299, 300, 301):
            body = self.bulletin("active" + str(n))
            self.assertEqual(body["more"], n > 300)
            self.assertEqual(
                [r[0] for r in body["items"]], self.doc["ids"][: min(n, 300)]
            )
            self.change(body, "more", n <= 300)
        self.change(
            self.bulletin("active301")["items"],
            -1,
            self.catalog("active301")["items"][300],
        )
        self.change(self.catalog("active301"), "more", True)

    def test_overflow_recovery(self):
        report = lab.check()["capacity"]
        self.assertEqual(
            report["mixed"]["recoveredSku"], ["BU-299", "BU-300", "BU-301", "BU-304"]
        )
        self.assertEqual(
            report["withdraw"]["recoveredSku"], ["BU-300", "BU-301", "BU-304"]
        )
        self.assertEqual(report["backTo300"]["recoveredSku"], [])
        self.assertFalse(self.bulletin("withdraw")["items"][-1][5])
        self.change(
            self.bulletin("mixed"), "items", self.bulletin("mixed")["items"][::-1]
        )
        self.change(self.catalog("mixed"), "items", self.bulletin("mixed")["items"])
        self.change(self.bulletin("withdraw"), "more", False)
        self.change(self.bulletin("backTo300"), "more", True)


class SellerPaired(unittest.TestCase):
    def setUp(self):
        self.doc = json.loads(lab.PAIR.read_bytes())
        self.obs = self.doc["pieces"]

    def test_same_catalog(self):
        summary = lab.paired(self.doc)
        self.assertEqual(summary["catalogAndStoreMatches"], 500)
        self.assertEqual(
            [row["active"] for row in summary["observed"].values()], [0, 25, 65, 100, 0]
        )
        self.assertEqual(
            [
                row["directFutureRows"]["watchlist"]
                for row in summary["observed"].values()
            ],
            [100, 75, 35, 0, 0],
        )
        for row in summary["observed"].values():
            self.assertEqual(row["directFutureRows"]["catalog"], 0)
            self.assertEqual(row["directFutureRows"]["bulletin"], 0)

    def test_hidden_price_changed(self):
        self.obs["before"]["catalog"]["body"]["items"][0][6] = 90000
        with self.assertRaises(ValueError):
            lab.paired(self.doc)

    def test_stale_store(self):
        self.obs["first"]["store"]["rows"][0][3] = "120000"
        with self.assertRaises(ValueError):
            lab.paired(self.doc)

    def test_early_next(self):
        self.obs["second"]["bulletin"]["body"]["next"] -= 1
        with self.assertRaises(ValueError):
            lab.paired(self.doc)

    def test_crossing_window(self):
        self.obs["third"]["store"]["done"] = (self.doc["start"] + 12) * 1000
        with self.assertRaises(ValueError):
            lab.paired(self.doc)


if __name__ == "__main__":
    unittest.main()
