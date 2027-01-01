"""Cross-check the public paired quote file, kit and the sampling comparison."""

import csv
import io
import unittest
import zipfile

from optional import booth
from tools import booth_kit as kit
from tools import booth_page as page


class BoothKit(unittest.TestCase):
    def test_release(self):
        archive = kit.package()
        self.assertEqual(archive, kit.package())
        with zipfile.ZipFile(io.BytesIO(archive)) as bundle:
            self.assertEqual(len(bundle.namelist()), 8)
            self.assertIsNone(bundle.testzip())
            html = bundle.read("OfferWatch-Booth/docs/booth.ko.html")
            self.assertEqual(html, page.build())
            self.assertEqual(html, page.PAGE.read_bytes())
            self.assertIn(b"connect-src 'none'", html)
            self.assertNotIn(b"<script src=", html)

    def test_paired_csv_drawn_from_real_runs(self):
        archive = booth.load()["shops"][0]
        scenes = ("across", "joint", "cancel")
        lookup = {c["scene"]: c["runs"] for c in archive["cases"]}
        data = (kit.ROOT / "examples/booth/cart.csv").read_text().splitlines()
        source = list(csv.DictReader(data))
        self.assertEqual(len(source), 6)
        for i, row in enumerate(source):
            self.assertEqual(row["scope"], "A.63122")
            self.assertEqual(int(row["rev"]), 1 + i // 2)
            self.assertEqual(row["mode"], ["full", "single"][i % 2])
            self.assertEqual((row["sku"], int(row["unit"])), ("X03", 9703))
            result = lookup[scenes[i // 2]][row["mode"]]["rows"]["63122"]["X03"]
            self.assertEqual(
                [int(row[key]) for key in ("ship", "fee", "total")], result
            )

    def test_paired_prefix_is_insufficient(self):
        # Per store, scene and region, compare the first k guest carts.
        # Use the full quote on mismatch, then pay for just the chosen
        # route for the remaining SKUs. Both routes are paid on sample rows.
        data = booth.load()
        expected = {
            1: (4612, 52),
            2: (4808, 52),
            4: (5552, 4),
            24: (9408, 2),
            48: (13824, 0),
        }
        for k, pair in expected.items():
            calls = wrong = 0
            for shop in data["shops"]:
                for case in shop["cases"]:
                    routes = case["runs"]
                    for region in booth.REGIONS:
                        truth = routes["full"]["rows"][region]
                        proposed = routes["single"]["rows"][region]
                        keys = sorted(truth)
                        reject = any(truth[sku] != proposed[sku] for sku in keys[:k])
                        calls += k * 4 + (len(keys) - k) * (3 if reject else 1)
                        wrong += sum(
                            not reject and truth[sku] != proposed[sku]
                            for sku in keys[k:]
                        )
            self.assertEqual((calls, wrong), pair)
