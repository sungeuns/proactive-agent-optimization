import hashlib
import json
import unittest

from optional.wake_evidence import LANES, REPORT, audit


class WakeEvidence(unittest.TestCase):
    def data(self):
        return json.loads(REPORT.read_bytes())

    def test_frozen_run(self):
        self.assertEqual(
            hashlib.sha256(REPORT.read_bytes()).hexdigest(),
            "5e7b8cef656dc5983bbd7caf02935933552170236cee80622c67dff9399b66e0",
        )
        s = audit(self.data())
        self.assertEqual(s["callbacks"], 108)
        for key in LANES:
            row = s["paths"]["all"][key]
            self.assertEqual(row["eligible"], 17)
            self.assertEqual(row["wrong"], 0)
            self.assertEqual(s["paths"]["controls"][key]["receipts"], 0)
        normal = s["paths"]["normal"]
        self.assertEqual(
            [normal[k]["confirmed"] for k in LANES], [6, 6, 8, 9, 9, 9, 9, 9]
        )
        self.assertEqual(
            [normal[k]["receipts"] for k in LANES], [6, 6, 9, 9, 9, 9, 9, 9]
        )
        self.assertEqual(
            [s["paths"]["all"][k]["confirmed"] for k in LANES],
            [9, 9, 13, 14, 10, 13, 11, 17],
        )

    def test_reject_modified_cache(self):
        for field, value in [
            ("control", "public,max-age=3"),
            ("date", ""),
            ("status", 304),
            ("bytes", 0),
            ("price", 100000),
            ("age", "15"),
        ]:
            d = self.data()
            d["trials"][0]["rounds"][0]["readings"]["fixed"][field] = value
            with self.subTest(field=field), self.assertRaises(RuntimeError):
                audit(d)

    def test_reject_missing_or_early_wake(self):
        for field, value in [("id", "bad"), ("called", 1), ("due", 1)]:
            d = self.data()
            d["trials"][0]["rounds"][1]["wake"][field] = value
            with self.assertRaises(RuntimeError):
                audit(d)
        d = self.data()
        d["trials"][0]["rounds"].pop()
        with self.assertRaises(RuntimeError):
            audit(d)

    def test_no_budget_or_cart_substitution(self):
        d = self.data()
        r = d["trials"][0]
        r["rounds"][0]["calls"]["fixed"]["next"] = r["base"] + 2150
        with self.assertRaises(RuntimeError):
            audit(d)
        d = self.data()
        rnd = next(r for r in d["trials"][0]["rounds"] if r["carts"])
        next(iter(rnd["carts"].values()))[0]["shipping"] = 123
        with self.assertRaises(RuntimeError):
            audit(d)

    def test_cannot_upgrade_unknown_or_erase_receipt(self):
        d = self.data()
        d["trials"][7]["screens"]["edge"]["score"]["confirmed"] = True
        with self.assertRaises(RuntimeError):
            audit(d)
        d = self.data()
        d["trials"][0]["receipts"]["edge"] = []
        with self.assertRaises(RuntimeError):
            audit(d)

    def test_change_requires_separate_evidence(self):
        for index, field in [(9, "adjusted"), (16, "revoked"), (18, "shipping")]:
            d = self.data()
            d["trials"][index][field] = None
            with self.assertRaises(RuntimeError):
                audit(d)
        d = self.data()
        d["orders"] = 1
        with self.assertRaises(RuntimeError):
            audit(d)
