"""Local archive, withdrawal hints, replay evidence and screen regressions."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from optional import lantern_latch_kit as kit
from optional import lantern_latch_recall as recall
from optional import lantern_latch_trial as trial
from tools import lantern_latch_cancel as device


class Recall(unittest.TestCase):
    def test_same_price_different_addresses_and_malformed_hints(self):
        active = {"item": 10, "series": "ShopTrial", "sku": "LOC01", "seq": 1}
        body = active | {
            "seq": 2,
            "totals": [["00000", "63121", 98000], ["63122", "99999", 99000]],
        }

        def close(board, code="63122"):
            return device.should_close(board, active, code, 99000)

        self.assertFalse(close(body))
        self.assertTrue(close(body, "63121"))
        self.assertFalse(close(body, "99999"))
        for extra in (
            {"seq": True},
            {"item": 11},
            {"seq": 1},
            {"seq": 3},
            {"totals": []},
            {"totals": [["00001", "99999", 99000]]},
            {"totals": [["00000", "99998", 99000]]},
            {"totals": [["00000", "63121", 98000], ["63121", "99999", 99000]]},
        ):
            self.assertTrue(close(body | extra))
        for raw in (
            b"[]",
            b'["old",["flat_rate:8"]]',
            b'["a",["x"]]',
            b'["a",["flat_rate:8","flat_rate:8"]]',
        ):
            self.assertEqual(recall.lab.selection(raw, "a"), [])

    def test_all_three_sets_of_recordings(self):
        result = trial.verify(trial.load())
        self.assertEqual(result["score"]["continuous"], {"correct": 5, "silent": 4})
        for variant in (False, True):
            doc = recall.load(variant)
            costs = recall.verify(doc, variant)["costs"]
            self.assertEqual(costs["scope"]["early"], 0 if variant else 4)
            self.assertEqual(len(costs["scope"]["blank"]), 6)
            self.assertLess(10 * costs["scope"]["sum"], costs["timeout"]["sum"])
            doc["cases"][0]["arms"]["scope"]["samples"][-1][1] = "99000"
            with self.assertRaises(ValueError):
                recall.verify(doc, variant)

    def test_ended_and_fabricated_screen_data(self):
        for mutation in ("display", "truth", "issued"):
            doc = trial.load()
            entry = doc["rows"][5]
            if mutation == "display":
                entry["display"]["arms"]["continuous"]["amount"] = 99000
            if mutation == "truth":
                entry["live_cart"][1]["cart"]["totals"]["total_price"] = "1"
            if mutation == "issued":
                entry["issued"][1]["prices"][1][2] = 99000
            with self.assertRaises(ValueError):
                trial.verify(doc)

    def test_archive_separate_new_episode_and_withdrawal(self):
        web, content = kit.build()
        with (
            tempfile.TemporaryDirectory() as folder,
            zipfile.ZipFile(io.BytesIO(content)) as z,
        ):
            self.assertIsNone(z.testzip())
            z.extractall(folder)
            root = Path(folder) / kit.NAME
            self.assertEqual((root / kit.WEB).read_bytes(), web)
            for options in ([], ["--withdraw"]):
                raw = subprocess.run(
                    [
                        sys.executable,
                        "-I",
                        "-B",
                        "tools/lantern_latch_demo.py",
                        "63122",
                        "100000",
                        *options,
                    ],
                    cwd=root,
                    capture_output=True,
                    timeout=10,
                    check=True,
                )
                rows = json.loads(raw.stdout)
                self.assertEqual(len(rows), 9)
                initial = [x["first_krw"] for x in rows if x["first_krw"]]
                new = [x["new_krw"] for x in rows if x["new_krw"]]
                self.assertEqual(
                    initial, [] if options else [99000, 99000, 98000, 100000, 99000]
                )
                self.assertEqual(new, [] if options else [99000, 98000])
