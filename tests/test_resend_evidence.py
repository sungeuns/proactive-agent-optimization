import json
import unittest
from copy import deepcopy

from optional import resend_evidence as e
from optional.resend_panel import KEYS, SAMPLE


class ResendEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = e.load()
        cls.trace = json.loads(e.RESULT.read_bytes())["rows"]

    def test_fixed_cases(self):
        self.assertEqual(self.rows, json.loads(SAMPLE.read_bytes()))
        self.assertEqual(sum(r["eligible"] for r in self.rows[:20]), 15)
        self.assertEqual(sum(r["eligible"] for r in self.rows[20:]), 6)
        for field, values in [
            ("checks", [15, 15, 15, 15, 15, 15, 15, 240]),
            ("saved", [5, 9, 9, 11, 11, 13, 13, 15]),
            ("best_saved", [0, 6, 6, 9, 9, 12, 12, 15]),
            ("confirmed", [5, 9, 7, 10, 9, 12, 11, 13]),
            ("unknown", [0, 0, 3, 1, 3, 1, 2, 2]),
            ("lowest", [0, 6, 5, 9, 8, 11, 11, 13]),
        ]:
            self.assertEqual(
                [sum(r["by"][k][field] for r in self.rows[:20]) for k in KEYS], values
            )

    def test_time_and_permission_boundaries(self):
        for r in self.trace:
            for key in KEYS:
                x = r["read"][key]
                self.assertNotEqual(x["decision"], "slow")
                self.assertNotIn(None, x["calls"])
                self.assertTrue(
                    all(0 <= q["start"] <= q["end"] < 4000 for q in x["calls"])
                )
                if r["local"]["revoked"]:
                    self.assertEqual(x["calls"], [])
                    self.assertIsNone(x["http"])
                    self.assertFalse(x["mail"])
                if x["decision"] == "recorded":
                    self.assertEqual(x["replay"], "inactive")
                self.assertEqual(self.rows[r["n"]]["by"][key]["bad"], 0)

    def test_wrong_revision_in_either_direction(self):
        reverse = self.rows[5]["by"]
        self.assertEqual(reverse["last"]["revision"], 1)
        self.assertEqual(reverse["typed"]["revision"], 1)
        self.assertEqual(reverse["revision"]["revision"], 2)
        self.assertEqual(reverse["merge"]["http"], 304)
        self.assertEqual(self.rows[9]["by"]["merge"]["http"], 200)
        self.assertEqual(self.rows[13]["by"]["merge"]["revision"], 2)
        self.assertEqual(self.rows[13]["by"]["merge"]["http"], 200)
        both = self.rows[18]["by"]
        self.assertEqual(both["merge"]["saved"], 1)
        self.assertEqual(both["merge"]["best_saved"], 0)
        self.assertEqual(both["all"]["best_saved"], 1)
        self.assertEqual(self.rows[22]["by"]["merge"]["http"], 503)
        self.assertEqual(self.rows[24]["by"]["retry"]["checks"], 2)

    def test_tamper(self):
        for keys, v in [
            (("sent", "typed", 0, 2), 4),
            (("read", "typed", "mail", 0), "bad"),
            (("read", "merge", "http", "status"), 200),
            (("read", "page", "http", "body"), ""),
            (("read", "merge", "http", "sent"), '"OTHER:2"'),
            (("change", 0), -9999),
            (("read", "revision", "revision"), 1),
            (("screens", "last", "score", "confirmed"), False),
            (("control", 0, "quote", "total"), 99999),
            (("read", "last", "calls", 0, "start"), -1),
            (("receipts", "last", "code"), "perk02"),
            (("local", "revoked"), True),
        ]:
            row = deepcopy(self.trace[0])
            parent = row
            for k in keys[:-1]:
                parent = parent[k]
            parent[keys[-1]] = v
            with self.assertRaises(ValueError):
                e.audit(row, 0)

    def test_lag_grid(self):
        rows = e.load(e.lag.OUT, True)
        self.assertEqual(rows, json.loads(SAMPLE.with_name("lag.json").read_bytes()))
        self.assertEqual(
            [x["winner"] for x in rows[:12]], [f"perk{i:02d}" for i in range(1, 13)]
        )
        for field, values in [
            ("requests", [12, 24, 32, 36, 12, 0, 0, 0]),
            ("checks", [0, 4, 8, 12, 12, 23, 78, 144]),
            ("saved", [0, 4, 8, 12, 12, 2, 12, 12]),
            ("confirmed", [0, 4, 7, 12, 12, 2, 12, 12]),
            ("unknown", [0, 0, 1, 0, 0, 0, 0, 0]),
        ]:
            self.assertEqual(
                [sum(r["by"][k][field] for r in rows[:12]) for k in e.lag.LANES], values
            )
        for r in rows:
            self.assertTrue(all(not v["bad"] for v in r["by"].values()))
        self.assertEqual(rows[12]["by"]["four"]["saved"], 0)
        self.assertEqual(rows[12]["by"]["largest"]["saved"], 1)
        self.assertTrue(
            all(v["checks"] == v["requests"] == 0 for v in rows[-1]["by"].values())
        )
        row = json.loads(e.lag.OUT.read_bytes())["rows"][0]
        row["replica"] = [3300, 3300]
        with self.assertRaises(ValueError):
            e.audit(row, 0, True)
