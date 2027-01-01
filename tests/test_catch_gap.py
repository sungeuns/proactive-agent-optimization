"""Cold starts, merchant input and counterexamples in the shipped discovery kit."""

import inspect
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from optional import catch_window_page as page
from tools import offerwatch_catch_gap_catalog as catalog

w = page.w


class DiscoveryArchive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.contents = page.package()

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.kit = self.home / page.ARCHIVE
        self.kit.write_bytes(self.contents)
        self.db = self.home / "visits.db"
        with zipfile.ZipFile(self.kit) as z:
            self.docs = {k: z.read(k) for k in z.namelist()}

    def launch(self, *args, data=b"", code=0):
        run = subprocess.run(
            [sys.executable, "-I", "-B", str(self.kit), "discover", *args],
            input=data if isinstance(data, bytes) else w.encode(data).encode(),
            cwd=self.home,
            capture_output=True,
            timeout=6,
            check=False,
        )
        self.assertEqual(run.returncode, code, run.stderr)
        self.assertFalse(run.stderr)
        return w.read(run.stdout)

    def test_offline_demo(self):
        for guide, source in [("STORE", "catch-gap-shop"), ("DISCOVER", "catch-gap")]:
            self.assertEqual(
                self.docs[guide + ".ko.md"],
                (page.ROOT / "pilot" / (source + ".ko.md")).read_bytes(),
            )
        self.assertEqual(
            self.launch("demo"),
            {
                "verified": [
                    {"sku": "WX-1", "total": 99000, "end_known": True},
                    {"sku": "WX-4", "total": 96000, "end_known": False},
                ],
                "simulation": True,
                "displays": 0,
                "orders": 0,
            },
        )
        self.assertEqual(list(self.home.iterdir()), [self.kit])

    def test_merchant_example_uses_raw_array(self):
        guide = self.docs["STORE.ko.md"].decode()
        packet = page.discover.scan_input
        self.assertIn(inspect.getsource(packet), guide)
        raw = self.docs["products.json"]
        catalog_rows = w.read(packet("visit", 12345, raw))["products"]
        self.assertEqual(catalog_rows, json.loads(raw))
        self.assertTrue(all("id" in item for item in catalog_rows))
        summary = catalog.normalize(
            raw, w.read(self.docs["discover.json"])["policy"]["skus"]
        )
        self.assertEqual([p["sku"] for p in summary if p["on_sale"]], ["WX-1", "WX-4"])
        with self.assertRaises(ValueError):
            packet("visit", 12345, b'[{"id":1,"id":2}]')
        with self.assertRaises(ValueError):
            packet("visit", 12345, b'["' + b"a" * 131060 + b'"]')

    def test_preview_round_trip(self):
        config = w.read(self.docs["discover.json"])
        p = config["policy"]
        self.assertFalse(config["allow_catalog"] or p["consent"])
        first = self.launch("preview", data=config)
        self.assertEqual(first["times_ms"], [p["slots_ms"][i] for i in (1, 4)])
        second = self.launch("preview", data=config | {"rows": []})
        self.assertEqual(second["times_ms"], [p["slots_ms"][i] for i in (2, 5)])
        self.assertEqual(
            self.launch("preview", data=config | {"max_gap": 1}),
            {"status": "impossible", "minimum_gap": 2},
        )
        for invalid in [
            config | {"priority": "recommend"},
            config | {"endpoint": "external"},
            config | {"allow_catalog": 1},
            b'{"a":2,"a":1}',
        ]:
            self.assertEqual(
                self.launch("preview", data=invalid, code=2), {"status": "hold"}
            )
        self.assertFalse(self.db.exists())

    def test_two_distinct_grants_and_cold_restart(self):
        data = self.launch("example")
        for consent, allow in ((False, False), (False, True), (True, False)):
            data["policy"]["consent"] = consent
            data["allow_catalog"] = allow
            self.assertEqual(
                self.launch("start", self.db, data=data, code=2), {"status": "hold"}
            )
            self.assertFalse(self.db.exists())
        data["allow_catalog"] = True
        submitted = self.launch("start", self.db, data=data)
        self.assertEqual(submitted["remaining"], 2)
        self.assertEqual(self.launch("next", self.db), submitted)
        self.assertEqual(self.launch("take", self.db), submitted)
        self.assertEqual(self.launch("cancel", self.db), {"status": "cancelled"})
        self.assertEqual(self.launch("wait", self.db), {"status": "cancelled"})
        self.assertEqual(self.db.stat().st_mode & 0o777, 0o600)

    def test_rearranging_the_same_three_notices(self):
        stats = page.disclosure_sweep()
        self.assertEqual(sum(x["size"] for x in stats.values()), 384)
        self.assertEqual(
            stats["3-spread-3"],
            {
                "size": 20,
                "all_six": 19,
                "better": 7,
                "worse": 1,
                "hits": 117,
                "base": 111,
            },
        )
        self.assertEqual(stats["3-opening-3"]["hits"], 111)
        self.assertEqual(stats["3-spread-2"]["all_six"], 0)
