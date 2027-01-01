"""Same-width controls and failure semantics for the fixed 82-state replay."""

import itertools
import unittest

from optional import lantern_peak_controls as audit


class ProducerTests(unittest.TestCase):
    def test_plateau_and_non_reversible_cut(self):
        pub = audit.Publisher("rises", 1)
        docs = [
            pub.publish(v) for v in [98000, 104000, 104000, 96000, 99000, 98000, 100000]
        ]
        self.assertEqual(docs[3].rows, ((3, 104000),))
        self.assertEqual(docs[5].cut, 3)
        self.assertEqual(docs[6].rows, ())
        self.assertEqual(docs[6].cut, 3)
        self.assertEqual(docs[6].read(98000, 1, 100000)["status"], "unknown")
        self.assertEqual(docs[6].read(104000, 3, 100000)["status"], "entered")

    def test_invalid_input(self):
        with self.assertRaises(ValueError):
            audit.Publisher("rises", 0)
        store = audit.Publisher("changes", 2)
        for malformed in (False, "100000", 1000.5, -1):
            with self.assertRaises(ValueError):
                store.publish(malformed)

    def test_complete_prefix_oracle_with_retention(self):
        # Independent full-prefix oracle, then discard anything before the cut.
        for s in itertools.product((98000, 100000, 100001, 104000), repeat=6):
            runs = [(j, v) for j, v in enumerate(s, 1) if j == len(s) or v != s[j]]
            rising = [
                (r, v)
                for i, (r, v) in enumerate(runs[:-1])
                if i > 0 and runs[i - 1][1] < v and v > max(s[r:])
            ]
            for method, expected in (("changes", runs[:-1]), ("rises", rising)):
                for cap in (1, 2, 8):
                    producer = audit.Publisher(method, cap)
                    for v in s:
                        doc = producer.publish(v)
                    self.assertLessEqual(len(doc.rows), cap)
                    self.assertEqual(
                        doc.rows, tuple(p for p in expected if p[0] > doc.cut)
                    )
                    for j, v in enumerate(s[:-1], 1):
                        answer = doc.read(v, j, s[-1])
                        expected_entry = s[-1] <= audit.BUDGET < max(s[j - 1 : -1])
                        if answer["status"] == "unknown":
                            self.assertGreater(doc.cut, j)
                        else:
                            self.assertEqual(answer["check"], expected_entry)


class FixedReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = audit.verify()
        cls.models = cls.doc["models"]

    def test_measured(self):
        self.assertEqual(
            self.doc["measured"]["two"],
            {"bytes": 16833, "gzip": 12635, "carts": 7, "shown": 7},
        )
        self.assertEqual(
            self.doc["measured"]["peaks"],
            {"bytes": 16959, "gzip": 12630, "carts": 14, "shown": 14},
        )
        self.assertEqual(
            [r["return"] for r in self.doc["intervals"] if len(r["entries"]) > 1],
            [44, 77],
        )

    def test_visit_denominators(self):
        for row in self.models.values():
            v = row["visits"]
            self.assertEqual(
                [
                    v[k]
                    for k in (
                        "entries",
                        "expired",
                        "superseded",
                        "ended_outside",
                        "observable",
                        "direct",
                        "hidden",
                    )
                ],
                [19, 5, 3, 2, 14, 3, 11],
            )
            self.assertEqual(v["expired"] + v["missed"] + v["checks"], 19)
            self.assertEqual(v["merged"], 0)
            self.assertEqual(row["pairs"]["windows"], 3321)
            self.assertEqual(row["pairs"]["hidden"], 1660)
            self.assertEqual(row["cost"]["visits"]["pages"], 27)

    def test_control_not_just_more_storage(self):
        self.assertEqual(self.models["changes2"]["visits"]["returned"], 4)
        self.assertEqual(self.models["changes4"]["visits"]["returned"], 11)
        self.assertEqual(self.models["rises2"]["visits"]["returned"], 11)
        self.assertEqual(self.models["rises2"]["visits"]["cut_over_cursor"], 1)
        self.assertEqual(self.models["rises2"]["pairs"]["missed"], 0)
        self.assertEqual(self.models["rises8"]["floor_advanced_at"], [])

    def test_silent_loss_and_known_loss(self):
        s = self.models["rises2"]["sensitivity"]
        self.assertEqual(len(s["same_total"]), 6)
        self.assertEqual(s["affected_changed_only"]["hidden"], 36)
        self.assertEqual(s["affected_changed_only"]["merged"], 8)
        self.assertIn((17, 18), s["merged_runs"])
        self.assertNotIn(17, s["merged_at"])
        self.assertEqual(s["pooled"]["merged"], 8)
        self.assertEqual(s["only_at_visits"]["merged"], 11)
        self.assertEqual(self.models["changes2"]["visits"]["deferred"], 7)


if __name__ == "__main__":
    unittest.main()
