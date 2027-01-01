import hashlib
import json
import unittest

from optional.relay_evidence import EXTRA_LANES, FOLLOW, LANES, REPORT, audit
from tools import relay_report


class Evidence(unittest.TestCase):
    def test_offline_rebuild(self):
        self.assertEqual(relay_report.generate(), relay_report.OUTPUT.read_bytes())
        self.assertEqual(
            hashlib.sha256(REPORT.read_bytes()).hexdigest(),
            "5049c82558cc1ac0514ac88485e1938d7d41e3f49eda630ea5912d18eba0da7b",
        )
        rows = audit(json.loads(REPORT.read_bytes()))
        for group, field, expected in [
            ("all", "confirmed", [9, 9, 8, 14, 14, 15, 16, 16]),
            ("all", "received", [9, 9, 8, 15, 14, 15, 16, 16]),
            ("all", "accesses", [45, 45, 53, 45, 43, 44, 40, 47]),
            ("normal", "confirmed", [4, 4, 6, 9, 10, 10, 10, 10]),
            ("all", "quiet", [3] * 8),
            ("all", "eligible", [18] * 8),
            ("delivery", "confirmed", [2, 2, 0, 0, 0, 2, 2, 1]),
            ("lost", "confirmed", [1, 1, 0, 2, 0, 0, 0, 1]),
        ]:
            self.assertEqual([rows[group][k][field] for k in LANES], expected)

    def test_followup_panel(self):
        self.assertEqual(
            hashlib.sha256(FOLLOW.read_bytes()).hexdigest(),
            "c0178d745988f7a251dd3fdf69203cc1f28036100a12a1b193c347096f31129c",
        )
        rows = audit(json.loads(FOLLOW.read_bytes()), follow=True)
        self.assertEqual(
            [rows["all"][k]["confirmed"] for k in EXTRA_LANES], [3, 6, 3, 3, 0, 4, 4, 2]
        )
        self.assertEqual(
            [rows["all"][k]["accesses"] for k in EXTRA_LANES],
            [24, 25, 27, 27, 25, 25, 20, 26],
        )
        with self.assertRaises(RuntimeError):
            audit(json.loads(FOLLOW.read_bytes()))

    def test_edited_rules_and_wrong_price(self):
        d = json.loads(REPORT.read_bytes())
        d["trials"][13]["rounds"][4]["rules"]["before_coupon"] = False
        with self.assertRaises(RuntimeError):
            audit(d)
        d = json.loads(REPORT.read_bytes())
        d["trials"][1]["rounds"][1]["carts"]["priced"][0]["total"] = 99999
        with self.assertRaises(RuntimeError):
            audit(d)

    def test_evidence_required_for_every_call(self):
        for field, value in [("frame", ": idle\n\n"), ("reason", "above"), ("at", 2)]:
            d = json.loads(REPORT.read_bytes())
            d["trials"][0]["rounds"][7]["reads"]["priced"][field] = value
            with self.assertRaises(RuntimeError):
                audit(d)
        d = json.loads(REPORT.read_bytes())
        d["trials"][0]["rounds"][7]["calls"].pop("priced")
        with self.assertRaises(RuntimeError):
            audit(d)

    def test_no_upgrade_or_extra_attempts(self):
        d = json.loads(REPORT.read_bytes())
        d["trials"][1]["screens"]["calendar"]["score"]["confirmed"] = True
        with self.assertRaises(RuntimeError):
            audit(d)
        d = json.loads(REPORT.read_bytes())
        d["trials"][0]["rounds"][8]["reads"]["priced"] = {}
        with self.assertRaises(RuntimeError):
            audit(d)
        d = json.loads(REPORT.read_bytes())
        d["trials"][19]["revoked"] = None
        with self.assertRaises(RuntimeError):
            audit(d)

    def test_clock_reset_and_incomplete(self):
        d = json.loads(REPORT.read_bytes())
        d["trials"][0]["opening"]["both"] = [0, 0]
        with self.assertRaises(RuntimeError):
            audit(d)
        with self.assertRaises(RuntimeError):
            audit({"orders": 0, "trials": []})
