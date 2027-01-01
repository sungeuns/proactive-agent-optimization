import json
import random
import unittest
from collections import Counter
from unittest.mock import patch

from optional import catch_renew_firstreturn_capture as trial
from optional import catch_renew_firstreturn_size as lab


class TestSameScope(unittest.TestCase):
    def test_same_product_metadata(self):
        for state, prices in (
            ("fresh", [120000, 120000, 105000]),
            ("again", [105000, 120000, 105000]),
            ("same", [105000, 104000, 105000]),
        ):
            page = lab.app.publish("demo", "OW-D", 1, prices)
            raw = trial.pages(
                {"price": prices[0]},
                {
                    "price": prices[2],
                    "html": "",
                    "changes": [
                        ["OW-D", prices[1]],
                        ["other", 234],
                        ["OW-D", prices[2]],
                    ],
                },
            )["steps"]
            self.assertEqual(json.loads(raw), page)
            metrics = lab.compare(prices, "KRW")
            self.assertEqual(metrics["summary"], len(raw))
            self.assertEqual(metrics["full"], 97)
            self.assertEqual(metrics["summary"], 92 if state == "same" else 102)

    def test_windows_stop_at_unknown_or_start(self):
        history = [(1, 80), (2, 0), (3, 100), (4, 90)]
        self.assertEqual(lab.sequence(history, 3), (100, 90))
        self.assertIsNone(lab.sequence(history, 2))
        self.assertIsNone(lab.sequence(history, 0))
        self.assertEqual(lab.sequence([(1, 99), (8, 50)], 4), (99, 50))

    def test_exact_thresholds_independent(self):
        rng = random.Random(354)
        for _ in range(100):
            values = [rng.randrange(1, 10) for _ in range(rng.randrange(2, 12))]
            expected = Counter()
            caps = {n for p in values for n in (p - 1, p, p + 1) if n > 0}
            for s in range(len(values) - 1):
                for n in caps:
                    if values[-1] > n:
                        key = "above"
                    elif any(x > n for x in values[s:-1]):
                        key = "check"
                    else:
                        key = "same"
                    expected[key] += 1
            found = lab.compare(values, "USD")
            for key in ("above", "check", "same"):
                self.assertEqual(expected[key], found[key])

    def test_fault_in_summary_is_detected(self):
        original = lab.app.publish("demo", "OW-D", 1, [10, 15, 10])
        with (
            patch.object(lab.app, "publish", return_value=original | {"higher": []}),
            self.assertRaises(ValueError),
        ):
            lab.compare([10, 15, 10], "KRW")

    def test_aggregate_counts(self):
        data = lab.frozen()
        rows = [r["all"] for r in data["paths"].values()]
        self.assertEqual(sum(r["count"] for r in rows), 45511)
        self.assertEqual(sum(r["fullWins"] for r in rows), 45480)
        self.assertEqual(sum(r["fullGzipWins"] for r in rows), 45511)
        self.assertEqual(
            sum(r[k] for r in rows for k in ("check", "above", "same")), 337499
        )
        data["paths"]["28800"]["all"]["higher"] += 1
        with self.assertRaises(ValueError):
            lab.validate(data)
