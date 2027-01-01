"""Check the second author panel, later placement probes and operator files offline."""

import json
import unittest
from copy import deepcopy
from pathlib import Path

from optional import holdout_location as location
from optional.holdout_pages import agrees_with_freeze, manifest
from optional.woo import holdout_trial as trial
from tools import holdout_report as ui


class SecondPanel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = ui.source(True)

    def test_frozen(self):
        for repeat in (True, False):
            self.assertTrue(agrees_with_freeze(manifest(repeat=repeat), repeat=repeat))
            record = ui.source(repeat)["frozen"]
            self.assertTrue(agrees_with_freeze(record, repeat=repeat))
            self.assertFalse(
                agrees_with_freeze(dict(record, reader="x" * 64), repeat=repeat)
            )
        self.assertEqual(
            self.data["extract_digest"],
            "7f6c8d7c6098e4541cb6fe1696e2b2dd7aa1bdff052ecaf39e255bcbb5db4795",
        )
        self.assertEqual(
            self.data["frozen"]["reader"], ui.source(False)["frozen"]["reader"]
        )

    def test_repeat(self):
        grades = trial.verify(self.data, repeat=True)
        self.assertEqual(
            [grades[k]["success"] for k in trial.LANES], [3, 8, 4, 8, 2, 2, 2, 6]
        )
        self.assertTrue(all(s["miss"] + s["success"] == 8 for s in grades.values()))
        self.assertEqual(
            [
                row["layout"]
                for row in self.data["rows"]
                if not row["readings"]["excerpt_line"]
            ],
            ["R5", "R8"],
        )
        with self.assertRaises(RuntimeError):
            trial.verify(self.data)
        for field in ("ready", "cart_at", "epoch"):
            d = deepcopy(self.data)
            d["rows"][1][field] = 5001 if field != "epoch" else 1
            with self.assertRaises(RuntimeError):
                trial.verify(d, repeat=True)

    def test_placement_and_repeated_access(self):
        data = json.loads(location.REPORT.read_bytes())
        result = location.run(location.rows(), data["records"])
        self.assertEqual(result, data["results"])
        self.assertEqual(
            [sum(name in r["kept"] for r in result) for name in location.LABELS],
            [22, 6, 19, 24],
        )
        self.assertEqual(
            [sum(name in r["exact"] for r in result) for name in location.LABELS],
            [22, 9, 19, 24],
        )
        data["records"][2]["samples"][0]["results"]["text"]["text"] = "another quote"
        with self.assertRaises(RuntimeError):
            location.run(location.rows(), data["records"])

    def test_offline_build(self):
        self.assertEqual(ui.generate(), ui.OUTPUT.read_bytes())
        self.assertEqual(ui.card(), ui.CARD.read_bytes())
        self.assertNotIn(b"source_html", ui.card())
        self.assertNotIn(b"__HOLDOUT__", ui.card())
        self.assertEqual(ui.panel(True)["pairs"]["excerpt_line"]["pairs"]["B_only"], 4)
        self.assertEqual(ui.panel(True)["pairs"]["source_offer"]["pairs"]["B_only"], 5)
        with self.assertRaises(ValueError):
            ui.study(self.data, "unknown", "line")
        self.assertLess(Path(ui.CARD).stat().st_size, 20000)
