import json
import unittest
from copy import deepcopy

from optional import fresh_evidence as e
from optional import fresh_page
from optional.fresh_panel import KEYS


class TestFreshEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = e.load()
        cls.observed = json.loads(e.RESULT.read_bytes())["rows"]

    def test_measures(self):
        self.assertEqual(e.load(e.EARLY, True)[0]["by"]["html"]["saved"], 1)
        self.assertEqual(len(self.rows), 32)
        self.assertEqual(self.rows, json.loads(e.SAMPLE.read_bytes()))
        self.assertEqual(fresh_page.page(), fresh_page.PAGE.read_text())
        self.assertEqual(sum(x["eligible"] for x in self.rows), 28)
        for name, a, b in (
            ("confirmed", [0, 24, 24, 23, 6, 24, 24, 24], [0, 4, 2, 2, 1, 3, 2, 4]),
            ("saved", [0, 24, 24, 24, 6, 24, 24, 24], [0, 4, 2, 2, 1, 3, 2, 4]),
            ("gets", [0, 0, 0, 0, 0, 18, 6, 24], [0, 0, 0, 0, 0, 5, 2, 8]),
            ("checks", [0, 576, 24, 24, 48, 24, 24, 24], [0, 190, 2, 2, 7, 3, 2, 4]),
            ("bad", [0] * 8, [0] * 8),
            ("unknown", [0, 0, 0, 1, 0, 0, 0, 0], [0] * 8),
        ):
            for part, values in [(self.rows[:24], a), (self.rows[24:], b)]:
                self.assertEqual(
                    [sum(x["by"][k][name] for x in part) for k in KEYS], values
                )
        self.assertEqual(
            [x["by"]["linked"]["sensitivity"] for x in self.rows[:24]], [1] * 24
        )

    def test_no_replayed_receipts_or_hidden_personal_requests(self):
        for x in self.observed:
            name = "SIZE-" + str(x["case"][2])
            for lane in KEYS:
                raw = x["read"][lane]
                self.assertNotIn(None, raw["calls"])
                if x["case"][0] == "revoked":
                    self.assertNotIn(name, raw["targets"])
                for row in raw["calls"]:
                    self.assertIn(row["repeat"], ["inactive", "duplicate"])
        self.assertEqual(len({r["case"][2] for r in self.rows[:24]}), 24)

    def test_counterexamples(self):
        for idx, path, value in [
            (0, ("unknown",), []),
            (0, ("labels", "html", 1, 1), "SIZE-2/90000"),
            (0, ("read", "all", "calls", 3, "quote", "sku"), "SIZE-12"),
            (0, ("read", "fetch", "downloads"), []),
            (0, ("read", "all", "calls", 1, "queued"), 99999),
            (2, ("records", 1, "terms", "before_coupon"), False),
            (3, ("read", "three", "body"), "na"),
            (13, ("read", "one", "status"), "merged"),
            (13, ("read", "three", "calls", 0, "repeat"), "recorded"),
            (24, ("read", "last", "targets"), ["SIZE-2"]),
            (28, ("orders",), 1),
            (31, ("read", "three", "downloads", 0, 2), 10),
        ]:
            modified = deepcopy(self.observed[idx])
            obj = modified
            for name in path[:-1]:
                obj = obj[name]
            obj[path[-1]] = value
            with self.assertRaises(ValueError, msg=str(path)):
                e.audit(modified, idx)
