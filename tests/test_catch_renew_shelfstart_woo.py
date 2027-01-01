"""Replay the two WooCommerce studies without access to WooCommerce or a network."""

import copy
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from optional import catch_renew_shelfstart_woo as woo


class WooHistoryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tables = woo.catalog()
        cls.first = woo.read()
        cls.second = woo.read("-retry")

    def test_first_matrix_and_stock_counterexamples(self):
        result = woo.first(self.first, self.tables)
        for mode, tp, fp, fn, after in (
            ("endpoints", 12, 0, 32, 0),
            ("last_two", 24, 12, 20, 4),
            ("three", 36, 12, 8, 4),
            ("rates", 42, 12, 2, 4),
            ("rates_and_held", 42, 4, 2, 0),
        ):
            for key, false in [(mode, fp), (mode + "_recheck", after)]:
                self.assertEqual(
                    result["matrix"][key],
                    {"tp": tp, "fp": false, "fn": fn, "tn": 52 - false},
                )
        self.assertEqual(
            result["middle_probes"],
            {"prospective": 72, "if_history_already_retained": 52},
        )
        self.assertEqual(
            result["truth"]["0/plain/04524"], ["OW-A", "OW-C", "OW-D", "OW-E"]
        )
        self.assertEqual(result["truth"]["1/reserved/63122"], ["OW-A", "OW-B", "OW-E"])
        self.assertEqual(
            result["truth"]["1/fee/04524"], ["OW-B", "OW-C", "OW-D", "OW-E"]
        )
        self.assertNotIn("OW-B", result["candidates"]["rates_and_held"]["1/fee/04524"])

    def test_original_export_bytes_required(self):
        with TemporaryDirectory() as d:
            for name in woo.PHASE:
                file = name + ".csv"
                raw = (woo.CSV_DIR / file).read_bytes()
                if name == "inside":
                    raw = raw.replace(b"OW-C", b'"OW-C"')
                (Path(d) / file).write_bytes(raw)
            with self.assertRaisesRegex(ValueError, "export bytes"):
                woo.first(self.first, woo.catalog(Path(d)))

    def test_fresh_capture_replay(self):
        with TemporaryDirectory() as d:
            root = Path(d)
            followup = root / "retry"
            followup.mkdir()
            for name in woo.PHASE:
                file = name + ".csv"
                (root / file).write_bytes((woo.CSV_DIR / file).read_bytes())
            (root / "through-1.json").write_text(json.dumps(self.first))
            (followup / "through-1.json").write_text(json.dumps(self.second))
            self.assertEqual(woo.report([root, followup]), woo.report())

    def test_first_tampering(self):
        for field, value in [
            (("public", "held", "OW-C"), 0),
            (("public", "held", "OW-C"), True),
            (("public", "rates", "63122"), 4000),
            (("export", "sha256"), "stale"),
            (("export", "at"), 0),
            (("carts", "04524", "OW-A", "total"), 101001),
            (("carts", "04524", "OW-C", "error"), woo.OUT),
        ]:
            with self.subTest(field=field):
                doc = copy.deepcopy(self.first)
                part = doc["runs"][0]["worlds"]["reserved"]["inside"]
                for k in field[:-1]:
                    part = part[k]
                part[field[-1]] = value
                with self.assertRaises(ValueError):
                    woo.first(doc, self.tables)

    def test_retry_matrix(self):
        result = woo.retry(self.second, self.tables)
        for policy, tp, carts, signals in [
            ("change_only", 0, 0, 0),
            ("early", 4, 8, 0),
            ("late", 4, 8, 0),
            ("bounded", 6, 12, 0),
            ("held_signal", 6, 6, 12),
        ]:
            self.assertEqual(
                result["matrix"][policy],
                {
                    "tp": tp,
                    "fp": 0,
                    "tn": 2,
                    "fn": 6 - tp,
                    "retry_carts": carts,
                    "hold_reads": signals,
                },
            )
        self.assertEqual(len(result["expiry_revisit_ms"]), 2)

    def test_unseen_carts_and_unavailable_signal(self):
        rows = copy.deepcopy(self.second["runs"][0]["paths"]["free_held"])
        for row in rows:
            del row["public"]["held"]
        del rows[3]["cart"]
        self.assertEqual(woo.replay(rows, "early"), (True, 1, 0))
        self.assertEqual(woo.replay(rows, "bounded"), (True, 1, 0))
        del rows[2]["cart"]
        self.assertEqual(woo.replay(rows, "change_only"), (False, 0, 0))
        rows[1]["cart"]["error"] = woo.OUT
        self.assertEqual(woo.replay(rows, "bounded"), (False, 0, 0))

    def test_expiry_and_action_integrity(self):
        for key, value in [
            ("action", "release"),
            ("expiry", 0),
            ("db", 0),
            ("counts", [2, 2, 0]),
        ]:
            with self.subTest(key=key):
                doc = copy.deepcopy(self.second)
                row = doc["runs"][1]["paths"]["held_free"][3]
                row["state"][key] = value
                with self.assertRaises(ValueError):
                    woo.retry(doc, self.tables)


if __name__ == "__main__":
    unittest.main()
