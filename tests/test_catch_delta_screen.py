"""Exercise native evidence without depending on dbus, Xvfb or the user display."""

import base64
import copy
import json
import unittest
import zlib

from optional import catch_delta_screen as lab


class DeltaScreens(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = json.loads(lab.FILE.read_bytes())
        cls.measured = lab.verify(cls.doc)
        cls.logs = {w["name"]: w["logs"] for w in cls.doc["waves"]}

    def test_exact_pixels_and_no_duplicates(self):
        for lane in lab.LANES:
            rows = [scene[lane] for scene in self.measured.values()]
            self.assertEqual(sum(r["hit"] for r in rows), 2 if lane == "last" else 5)
            for row in rows:
                self.assertTrue(row["covered"])
                self.assertLessEqual(row["gap_ms"], 100)
                self.assertFalse(row["incorrect"] or row["wrong"])
                self.assertEqual(row["hit"], row["shown"])
                self.assertEqual(row["runs"], row["sends"])
                self.assertLessEqual(row["runs"], 1)
                if row["shown"]:
                    self.assertGreaterEqual(row["ms"], 3000)
                    self.assertGreater(row["margin_ms"], 0)

    def test_missing_final_step_compared_to_complete_replica(self):
        for scene in ("offline", "evicted", "torn"):
            result = self.measured[scene]
            for lane in ("full", "adaptive"):
                self.assertTrue(result[lane]["complete"] and result[lane]["hit"])
            self.assertFalse(result["last"]["complete"])
            self.assertFalse(result["last"]["shown"])
        for key in ("scheduled", "final"):
            self.assertTrue(all(r["hit"] for r in self.measured[key].values()))

    def test_torn_and_evicted_recoveries(self):
        self.assertEqual(self.logs["evicted"]["adaptive"]["kinds"], ["full"])
        self.assertEqual(self.logs["torn"]["adaptive"]["kinds"], ["delta", "full"])
        self.assertTrue(self.logs["torn"]["adaptive"]["held"])
        self.assertEqual(self.logs["offline"]["adaptive"]["kinds"], ["delta"])

    def test_revocation_and_deletion_win_over_quote(self):
        for lane in lab.LANES:
            for scene in ("cancel", "inflight"):
                log = self.logs[scene][lane]
                self.assertEqual(log["result"], "spent")
                self.assertEqual(log["retry"], "spent")
                self.assertEqual(log["calls"], 1)
                self.assertEqual(log["recheck"], 0)
                self.assertFalse(self.measured[scene][lane]["shown"])
        self.assertEqual(self.logs["inflight"]["adaptive"]["kinds"], ["delta", "delta"])

    def test_no_stale_card_or_fee_bypass(self):
        for lane in lab.LANES:
            for scene in ("expired", "late", "removed", "resumed"):
                self.assertEqual(self.logs[scene][lane]["calls"], 0)
            self.assertEqual(self.logs["fee"][lane]["result"], "over")
            self.assertFalse(self.measured["fee"][lane]["shown"])
        self.assertIn("late", lab.TARGET)
        self.assertNotIn("expired", lab.TARGET)

    def test_changed_recorded_duration_rejected(self):
        invalid = copy.deepcopy(self.doc)
        wave = invalid["waves"][0]
        frames = json.loads(zlib.decompress(base64.b64decode(wave["frames"])))
        frames["full"]["ms"] += 1
        wave["frames"] = base64.b64encode(
            zlib.compress(lab.agent.encode(frames))
        ).decode()
        with self.assertRaises(ValueError):
            lab.verify(invalid)

    def test_false_checkout_rejected(self):
        invalid = copy.deepcopy(self.doc)
        invalid["waves"][0]["logs"]["full"]["quote"]["price"] += 1
        with self.assertRaises(ValueError):
            lab.verify(invalid)

    def test_missing_scene_is_not_zeroed(self):
        invalid = copy.deepcopy(self.doc)
        del invalid["waves"][0]
        with self.assertRaises(ValueError):
            lab.verify(invalid)
