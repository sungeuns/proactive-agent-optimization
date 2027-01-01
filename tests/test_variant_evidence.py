import json
import unittest
from copy import deepcopy

from optional import variant_evidence as e
from optional import variant_page
from optional import variant_retry as retry
from optional.variant_panel import KEYS, K, Q


class VariantEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.records = json.loads(e.RESULT.read_bytes())["rows"]
        cls.rows = e.load()

    def test_actual_screen_results(self):
        self.assertEqual(len(self.rows), 40)
        self.assertEqual(self.rows, json.loads(e.SAMPLE.read_bytes()))
        self.assertEqual(variant_page.page(), variant_page.PAGE.read_text())
        for group, eligible, success, preferences in [
            (
                self.rows[:32],
                22,
                [16, 14, 14, 16, 22, 21, 22, 21],
                [13, 10, 10, 12, 22, 21, 19, 21],
            ),
            (self.rows[32:], 5, [1, 1, 2, 1, 2, 2, 2, 5], [1, 1, 1, 1, 2, 2, 2, 5]),
        ]:
            self.assertEqual(sum(r["eligible"] for r in group), eligible)
            for field, expected in [("confirmed", success), ("best", preferences)]:
                self.assertEqual(
                    [sum(r["by"][k][field] for r in group) for k in KEYS], expected
                )
        for field, n in (("unknown", 3), ("bad", 0), ("saved", 165), ("checks", 279)):
            self.assertEqual(sum(r["by"][k][field] for r in self.rows for k in KEYS), n)

    def test_disallow_false_savings_and_wrong_display(self):
        r = self.records[1]
        for field, path, new in [
            ("read", ("terms", "targets"), [Q]),
            ("read", ("terms", "replay"), "recorded"),
            ("control", (1, "quote", "total"), 1),
            ("calls", ("terms", 0, "sku"), "BED-SINGLE"),
            ("receipts", ("terms", "sku"), Q),
            ("labels", ("terms", 1, 1), Q + "/90000"),
            ("screens", ("terms", "score", "confirmed"), False),
            ("local", ("allowed", 1), "BED-SINGLE"),
            ("orders", (), 1),
        ]:
            altered = deepcopy(r)
            obj = altered
            steps = (field, *path)
            for k in steps[:-1]:
                obj = obj[k]
            obj[steps[-1]] = new
            with self.assertRaises(ValueError):
                e.audit(altered, 1)
        r = deepcopy(self.records[10])
        r["unknown"] = []
        with self.assertRaises(ValueError):
            e.audit(r, 10)

    def test_independent_raw_markup(self):
        body = self.records[1]["read"]["structured"]["body"]
        script = body[body.index("<script") :]
        expected = e.products(script)
        self.assertEqual(expected["items"], self.records[1]["items"])
        self.assertNotIn("terms", expected)
        for bad in [
            script * 2,
            script.replace("KRW", "USD", 1),
            script.replace("InStock", "Unknown", 1),
            script.replace("BED-KING", "BED-QUEEN"),
            script.replace('"sku":', '"sku":1,"sku":', 1),
        ]:
            with self.assertRaises(ValueError):
                e.products(bad)

    def test_injected_staleness_and_retries(self):
        data = retry.report()
        self.assertEqual(data, json.loads(retry.OUT.read_bytes()))
        self.assertEqual(data["normal"]["by"]["one"], [22, 22, 22])
        self.assertEqual(data["extra"]["by"]["probe"], [9, 5, 5])
        self.assertEqual(data["both_price"]["by"]["probe"], [0, 0, 0])
        self.assertEqual(data["both_price"]["by"]["all"], [64, 22, 22])
        for part in data.values():
            for record in part["rows"]:
                for method, option in record["choices"].items():
                    checks = option["checks"]
                    self.assertTrue(set(checks) <= {Q, K})
                    self.assertEqual(len(checks), len(set(checks)))
                    if record["n"] == 37:
                        self.assertFalse(checks)
                    if record["n"] == 32:
                        self.assertNotIn(K, checks)
                    if method == "all":
                        self.assertEqual(option["sku"], record["best"])
                    if method == "one":
                        self.assertLessEqual(len(checks), 1)
