"""Keep store snapshots separate from hypothetical individual interest lists."""

import shutil
import unittest

from optional import lantern_latch_feed_scale as scale


class FeedScale(unittest.TestCase):
    def test_size_weights_and_inclusive_thresholds(self):
        summary = scale.distribution({1: 50, 10: 45, 100: 4, 2000: 1})
        self.assertEqual(summary["sizes"], [1, 1, 10, 100, 2000])
        self.assertEqual(summary["ge10"], 50)
        self.assertEqual(summary["ge100"], 5)
        for bad in ({}, {0: 1}, {2001: 1}):
            with self.assertRaises(ValueError):
                scale.distribution(bad)

    def test_sources_retain_small_lists(self):
        stores, lists = scale.sources()
        self.assertEqual(stores["goodpharm"]["sizes"], [2, 235, 353, 478, 939])
        self.assertEqual(stores["netivhased"]["sizes"], [146, 506, 660, 727, 773])
        for key, count in (("lists", 1303), ("ge10", 1298), ("ge100", 1167)):
            self.assertEqual(sum(row[key] for row in stores.values()), count)
        for name, counts in (
            ("cosmetics_repeat", (88953, 66859, 1745, 5)),
            ("cosmetics_cart", (149247, 104391, 2036, 3)),
            ("electronics_repeat", (7550, 6776, 11, 0)),
            ("electronics_cart", (7942, 7178, 21, 0)),
        ):
            row = lists[name]
            self.assertEqual(
                tuple(row[k] for k in ("lists", "single", "ge10", "ge100")), counts
            )

    @unittest.skipUnless(shutil.which("node"), "Node.js seller export required")
    def test_public_price_or_private_budget_error_is_observable(self):
        _, files = next(scale.exports([5]))
        catalog = files["catalog"].encode().splitlines()
        private = files["lists"]["5"].encode()
        self.assertEqual(
            [r["origin"] for r in scale.individual(catalog, private)], [4, 2, 3]
        )
        with self.assertRaises(ValueError):
            scale.individual(catalog, private.replace(b"100001", b"100000"))
        # The higher peak does not change this recheck decision.
        catalog[0] = catalog[0].replace(b"100002", b"100003")
        with self.assertRaises(ValueError):
            scale.individual(catalog, private)

    @unittest.skipUnless(shutil.which("node"), "Node.js seller export required")
    def test_scan_matches_individual_checks_through_limit(self):
        report = scale.report()
        self.assertEqual(scale.OUT.read_bytes(), scale.folio.canonical(report))
        self.assertEqual(
            report["verified"], {"zip_scans": 50, "decisions": 8028, "rechecks": 4832}
        )
        runs = report["synthetic"]
        self.assertEqual(len(runs), 18)
        self.assertEqual(runs["2000"]["watched"]["2000"]["rechecks"], 1200)
        for n, expected in (("235", 26430), ("506", 56913), ("2000", 224933)):
            row = runs[n]
            self.assertEqual(row["catalog_bytes"], expected)
            for k in ("1", "5", n):
                actual = row["watched"][k]
                self.assertEqual(
                    actual["matched_public_bytes"], runs[k]["catalog_bytes"]
                )
                self.assertEqual(actual["private_bytes"], int(k) * 96)
