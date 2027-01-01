"""Test alternative sample assignments and lag thresholds independently."""

import unittest

from optional import catch_renew_dropgate as trial
from optional import catch_renew_dropgate_margin as replay


class DisplayMargin(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = replay.frozen()
        cls.result = replay.report(cls.doc)

    def test_primary_and_limited_windows(self):
        self.assertEqual(replay.digest(self.result), replay.SCORE)
        for ms in (15, 40, 50, 75):
            key = "forward0" if ms == 50 else f"limit{ms}"
            ref = trial.totals(self.doc, limit=ms, by="lead")
            for lead, z in self.result["cases"][key].items():
                for name, row in z.items():
                    original = ref[name, int(lead)]
                    for prop, key2 in (
                        ("known", "sampled"),
                        ("right", "correct"),
                        ("hidden", "hidden"),
                        ("invalid", "invalid"),
                        ("priceError", "priceError"),
                        ("wrong", "wrong"),
                    ):
                        self.assertEqual(row[prop], original[key2])

    def test_shift_phases(self):
        for offset in replay.SHIFTS:
            delayed = {
                "runs": [
                    {
                        **r,
                        "samples": [
                            {**s, "at": s["at"] + offset} for s in r["samples"]
                        ],
                    }
                    for r in self.doc["runs"]
                ]
            }
            ref = trial.totals(delayed, by="lead")
            for k, z in self.result["cases"][f"forward{offset}"].items():
                for mode, row in z.items():
                    self.assertEqual(row["wrong"], ref[mode, int(k)]["wrong"])
                    self.assertEqual(row["known"], row["stable"])

    def test_first_error(self):
        self.assertEqual(self.result["onset"], {"15": 5, "40": 31, "75": 64})
        for lead, boundary in self.result["onset"].items():
            self.assertEqual(
                replay.evaluate(self.doc, delay=boundary - 1)[lead]["pause"]["wrong"], 0
            )
            self.assertGreater(
                replay.evaluate(self.doc, delay=boundary)[lead]["pause"]["wrong"], 0
            )

    def test_timestamps_and_gaps(self):
        samples = [{"at": t, "values": k} for k, t in enumerate((3, 8, 99))]
        self.assertEqual(
            list(replay.windows(samples, 103, "center")),
            [(3, 6, 0), (6, 33, 1), (74, 99, 2)],
        )
        self.assertEqual(
            list(replay.windows(samples, 103, "backward")), [(3, 8, 1), (49, 99, 2)]
        )
        self.assertEqual(
            list(replay.windows(samples, 103)), [(3, 8, 0), (8, 58, 1), (99, 103, 2)]
        )
        for args in (("invalid", 0), ("forward", -1), ("center", True)):
            with self.assertRaises(ValueError):
                list(replay.windows(samples, 103, *args))
        with self.assertRaises(ValueError):
            list(replay.windows(samples[::-1], 103))
