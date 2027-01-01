"""Reconcile offline decisions with the live cart and screen records."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from optional import catch_renew_charge as study
from optional import catch_renew_charge_kit as kit
from tests.test_catch_renew_charge_parity import encode, scene_rows
from tools import offerwatch_renew_charge as charge


class CheckoutTrial(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        report = study.compute()
        cls.counts = report["summary"]
        cls.paired = report["paired"]
        cls.records = report["records"]
        cls.assertStored = report == json.loads(study.OUT.read_bytes())

    def test_main(self):
        self.assertTrue(self.assertStored)
        for fmt in ("html", "json"):
            for method, expected in zip(
                study.plan.METHODS, (24, 30, 36, 36, 36), strict=True
            ):
                main = self.counts["main"][fmt + "-" + method]
                self.assertEqual(
                    (main["eligible"], main["checks"], main["sustained"]),
                    (36, 36, expected),
                )
                self.assertEqual(set(self.paired[method]), {"yes-yes", "no-no"})
                for subset in ("main", "controls"):
                    row = self.counts[subset][fmt + "-" + method]
                    self.assertEqual(row["sent"], row["shown"])
                    self.assertEqual(row["shown"], row["sustained"])
                    self.assertLess(row["maxGapNs"], 100 * study.MS)
                    self.assertEqual(
                        row.get("lateFrames", 0) + row.get("lateCheck", 0), 0
                    )

    def test_without_publication_revision(self):
        for scene in study.plan.ALL:
            replay = charge.audit(encode(scene_rows(scene)).encode())
            for rep in self.records:
                for fmt in ("html", "json"):
                    for method in charge.METHODS:
                        live = rep[scene][fmt + "-" + method]
                        self.assertEqual(len(live["valid"]), replay["eligible"])
                        for k in ("checks", "rejected", "revised", "confirmed"):
                            self.assertEqual(
                                live["counts"].get(
                                    "sustained" if k == "confirmed" else k, 0
                                ),
                                replay[method][k],
                                (scene, method, k),
                            )

    def test_update_boundary(self):
        for rep in self.records:
            for fmt in ("html-", "json-"):
                for scene in ("oldOver", "afterOver"):
                    self.assertNotIn("OW-F", rep[scene][fmt + "both"]["visible"])
                    self.assertIn("OW-F", rep[scene][fmt + "recheck"]["visible"])
                    self.assertEqual(
                        "OW-F" in rep[scene][fmt + "versioned"]["visible"],
                        scene == "oldOver",
                    )
                row = rep["four"][fmt + "versioned"]
                self.assertEqual([len(row["valid"]), len(row["visible"])], [4, 3])

    def test_fee_and_receipt_integrity(self):
        shop = study.load("first")
        scene = shop["cases"][0]
        for obj, k, bad in (
            (scene["notice"], "fee", True),
            (scene["sale"], "fee_revision", 999),
            (scene["proof"]["OW-F"][2]["bill"], "fee", 0),
            (scene["lanes"][0]["turns"][0], "ok", True),
            (scene["lanes"][0]["turns"][0], "estimate", 99001),
            (scene["frames"][0][0], 1, "OW-F/99000"),
        ):
            original = obj[k]
            obj[k] = bad
            with self.assertRaises(ValueError):
                study.audit(shop, False)
            obj[k] = original

    def test_portable_catalog_requires_integer_time(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            for name, data in kit.engine().items():
                (p / name).write_bytes(data)
            cmd = [
                sys.executable,
                "-B",
                "-I",
                "-S",
                "notice.py",
                "catalog.json",
                "fee.html",
                "--format",
                "html",
                "--revision",
                "2",
            ]
            self.assertEqual(
                json.loads(subprocess.check_output(cmd, cwd=d))[0]["items"][-1][
                    "price"
                ],
                99001,
            )
            catalog = p / "catalog.json"
            raw = json.loads(catalog.read_bytes())
            for bad in (2000.1, True, 1e17):
                raw[0]["at"] = bad
                catalog.write_text(json.dumps(raw))
                failed = subprocess.run(cmd, cwd=d, capture_output=True, check=False)
                self.assertEqual((failed.returncode, failed.stdout), (2, b""))
