"""Offline tests for strict deadlines, private screen and matched receipt checks."""

import unittest
from copy import deepcopy

from optional import catch_span_dwell as study


def frame(ms, *, state="exact", begin=2120):
    display = study.trial.run.display
    stop = begin + ms
    moments = sorted(set(range(950, 6151, 50)) | {begin, stop, stop + 1})
    rows = [(t, state if begin <= t <= stop else "blank", t) for t in moments]
    trace = display._runs(rows)
    return {"trace": trace, "sends": [[2100, 1, 2110]], **display._summary(trace)}


class Dwell(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = study.read()
        cls.rows = study.audit(cls.doc)

    def test_policy_cutoffs(self):
        for left in range(1, 5001):
            for name in ("fixed", "adaptive"):
                choices = [3500] if name == "fixed" else [3500, 3150]
                allowed = [n for n in choices if n + 130 < left]
                self.assertEqual(
                    study.trial.duration(name, left), max(allowed, default=0)
                )
        with self.assertRaises(ValueError):
            study.trial.duration("adaptive", True)

    def test_real_receipts_and_displays(self):
        self.assertEqual(
            study.original(),
            {
                "html-full": 3231,
                "html-bands": 3343,
                "api-full": 3337,
                "api-bands": 3223,
            },
        )
        self.assertEqual(len(self.rows), 8)
        self.assertEqual(self.doc["after"]["orders"], 0)
        for test, row in zip(self.doc["waves"], self.rows, strict=True):
            self.assertEqual(row["origin"], test["edits"][1]["saved"])
            self.assertEqual(row["stop"], row["origin"] + 5000)
            self.assertLessEqual(row["left"], row["target"])
            for lane in ("fixed", "adaptive"):
                s = row[lane]
                self.assertTrue(s["covered"])
                self.assertLessEqual(s["gap"], 100)
                self.assertEqual((s["unknown"], s["wrong"]), (0, 0))
                self.assertEqual(s["runs"], int(s["sent"]))
                if s["timely"]:
                    self.assertGreaterEqual(s["ms"], 3000)
                    self.assertGreater(s["margin"], 0)

    def test_pixels_set_deadline_and_minimum(self):
        def score(f):
            return study.score(f, 1000, 6100, 2090, 3150)["timely"]

        self.assertTrue(score(frame(3000)))
        self.assertFalse(score(frame(2999)))
        self.assertFalse(score(frame(3100, state="wrong")))
        self.assertFalse(score(frame(3100, state="unknown")))
        self.assertFalse(score(frame(3879)))
        self.assertTrue(score(frame(3878)))
        self.assertFalse(score(frame(3100, state="blank")))

    def test_late_start_and_tampered_trace(self):
        row = frame(3150)
        row["sends"][0][0] = 2720
        row["sends"][0][2] = 2720
        with self.assertRaises(ValueError):
            study.score(row, 1000, 6100, 2090, 3150)
        row = frame(3000)
        row["ms"] += 1
        with self.assertRaises(ValueError):
            study.score(row, 1000, 6100, 2090, 3150)

    def test_eligibility_or_source_mutation(self):
        for path, value in [
            (("cart", "stock"), False),
            (("cart", "total"), 98000),
            (("edits", 1, "saved"), 1),
            (("edits", 0, "sale"), 2),
            (("review", "until_ms"), 3),
            (("planned", "fixed"), 3150),
            (("last", "body"), "{}"),
            (("mapping", "adaptive"), "A"),
            (("stats", "check"), 2),
        ]:
            doc = deepcopy(self.doc)
            target = doc["waves"][0]
            for key in path[:-1]:
                target = target[key]
            target[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                study.audit(doc)
