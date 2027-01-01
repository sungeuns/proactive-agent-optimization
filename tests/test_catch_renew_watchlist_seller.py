"""Recheck the WooCommerce allowlist, delivery and schedule evidence without PHP."""

import json
import unittest

from optional import catch_renew_watchlist_seller as seller


class WatchlistSeller(unittest.TestCase):
    def setUp(self):
        self.doc = json.loads(seller.TRACE.read_bytes())
        self.ev = self.doc["events"]

    def alter(self, obj, field, bad):
        initial = obj[field]
        try:
            obj[field] = bad
            with self.assertRaises(ValueError):
                seller.verify(self.doc)
        finally:
            obj[field] = initial

    def items(self, key):
        return self.ev[key]["body"]["items"]

    def test_observed(self):
        report = seller.check()
        self.assertEqual(report["observed"]["requests"], 108)
        self.assertEqual(report["observed"]["nativeFeeChecks"], 31)
        self.assertEqual(report["observed"]["maxProducts"], 100)
        self.alter(self.doc["activation"], "digest", "0" * 64)
        self.alter(self.ev["edge"], "cache", "public")
        self.alter(self.ev["unconfigured"], "customerTableQueries", 1)
        self.alter(self.ev["regular"]["input"], "ids", self.doc["ids"])

    def test_allowlist(self):
        for key in seller.EMPTY:
            with self.subTest(key=key):
                self.alter(self.ev[key]["body"], "items", self.items("regular"))
        self.alter(self.ev["query"]["body"], "items", self.items("regular"))
        self.alter(self.ev["limit"]["body"], "items", self.items("limit")[::-1])
        self.alter(self.items("limit"), 42, self.items("limit")[41])

    def test_unsupported(self):
        for key in seller.VIRTUAL:
            with self.subTest(key=key):
                self.alter(self.ev[key]["body"], "items", self.items("regular"))
        self.alter(self.items("regular")[1], 4, 5000)
        self.alter(self.ev["dropNative"], "nativeFee", 5000)
        self.alter(self.ev["raiseNative"]["record"], "cost", "5000")

    def test_visibility_and_revisions(self):
        self.alter(self.items("sold")[0], 5, True)
        self.alter(self.items("restocked")[0], 5, 1)
        self.alter(self.items("regular")[0], 3, 120000.0)
        self.alter(self.items("regular"), 0, self.items("regular")[0] + ["extra"])
        self.alter(self.items("shortened"), 0, self.items("reserved")[0])
        self.alter(self.items("cancel"), 0, self.items("postponed")[0])
        self.alter(self.items("noDates")[0], 6, 95000)

    def test_late_price_jobs(self):
        self.alter(self.ev["pending"]["record"], "stored", "95000")
        self.alter(self.items("pending")[0], 3, 120000)
        self.alter(self.ev["last"], "done", self.doc["end"] * 1000)
        self.alter(self.items("edge"), 0, self.items("last")[0])
        self.alter(self.items("lag")[0], 3, 95000)
        self.alter(self.ev["lag"]["record"], "stored", "120000")

    def test_budget_grid(self):
        grid = seller.check()["modeledBudgetGrid"]
        self.assertEqual(
            grid["fixed5000"], {"decisions": 420, "aboveBudget": 66, "missed": 45}
        )
        self.assertEqual(
            grid["watchlist"], {"decisions": 420, "aboveBudget": 0, "missed": 0}
        )
        self.alter(self.ev["grid500"], "nativeFee", 5000)
        self.alter(self.items("grid10500")[0], 4, 5000)
        for fee in range(500, 10501, 500):
            got = seller.compare(self.ev, fee)
            # Increasing the price by one step crosses one additional budget ceiling.
            self.assertEqual(got["missed"], sum(range(fee // 500)))
            self.assertEqual(got["aboveBudget"], sum(range(22 - fee // 500)))


if __name__ == "__main__":
    unittest.main()
