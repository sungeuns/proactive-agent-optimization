import json
import unittest

from optional import cutoff_woo as lab
from tools.sale_times import Invalid


class SaleEdits(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(lab.REPORT.read_bytes())
        self.score = lab.grade(self.data)
        self.cases = [case for shop in self.data["stores"] for case in shop["cases"]]

    def test_recorded_races(self):
        rows = self.score["choices"]
        for name, expected in {
            "price": (16, 24, 40),
            "saved": (8, 24, 40),
            "window": (8, 16, 40),
            "sql_stop": (8, 6, 40),
            "sql_retry": (14, 6, 56),
            "twice": (16, 0, 80),
        }.items():
            row = rows[name]
            self.assertEqual((row["hits"], row["wrong"], row["get"]), expected)
            self.assertEqual(row["hits"] + row["missed"], 16)
        self.assertEqual(
            rows["sql_retry"]["false_by_stage"],
            {"loaded": 0, "rated": 0, "built": 0, "read": 6},
        )
        self.assertEqual(len(self.cases), 40)

    def test_renewal_is_a_new_campaign(self):
        reopen = [c for c in self.cases if c["name"] == "reopen"]
        self.assertEqual(len(reopen), 8)
        for c in reopen:
            old, new = c["first"]["window"], c["retry"]["window"]
            self.assertNotEqual(old["instance"], new["instance"])
            for key in ("from", "until", "campaign"):
                self.assertEqual(old[key], new[key])
        reopen[0]["edits"][-1]["data"]["instance"] = reopen[0]["first"]["window"][
            "instance"
        ]
        with self.assertRaises(Invalid):
            lab.grade(self.data)

    def test_boundary(self):
        self.assertEqual(len(self.score["edges"]), 4)
        self.assertEqual(sum(edge[3] for edge in self.score["edges"]), 2)
        for a, b, c, _, d in self.score["edges"]:
            self.assertTrue(0 < a <= b < 1000 < c < d)
        self.data["stores"][0]["edges"][0]["after"]["amount"] = lab.DEAL
        with self.assertRaises(Invalid):
            lab.grade(self.data)

    def test_later_clock(self):
        for c in self.data["delayed"]:
            w = c["inflight"]["window"]
            self.assertGreater(w["read"] * 1000, c["edits"][0]["saved"])
            error = 50 if c["name"] != "unchanged" else 0
            self.assertEqual(abs(w["until"] - c["retry"]["window"]["until"]), error)
        self.assertEqual(self.score["delayed_20s"]["sql_retry"]["wrong"], 0)
        self.assertEqual(self.score["second_read_20s"]["wrong"], 3)

    def test_guard_timing(self):
        q = self.cases[0]["inflight"]
        q["checked"] = False
        with self.assertRaises(Invalid):
            lab.grade(self.data)
        q["checked"] = True
        q["marks"]["released"] = q["marks"]["hold"] - 1
        with self.assertRaises(Invalid):
            lab.grade(self.data)

    def test_no_cart_keys(self):
        raw = lab.REPORT.read_bytes()
        for word in (
            b"token",
            b"nonce",
            b"postcode",
            b"address",
            b"eyJ",
            b'"key"',
            b'"check"',
        ):
            self.assertFalse(word in raw, word)
        self.cases[0]["first"]["window"]["check"] = "sensitive"
        with self.assertRaises(Invalid):
            lab.grade(self.data)
