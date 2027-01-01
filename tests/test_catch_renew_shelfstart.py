"""Proof by small-domain enumeration plus the public cohort and packaged pilot."""

import io
import itertools
import json
import unittest
import zipfile

from optional import catch_renew_shelfstart_kit as kit
from optional import catch_renew_shelfstart_peaks as trial


class ShopTrial(unittest.TestCase):
    def test_exhaustive(self):
        cases = [(None, 0), (None, 2), (1, 1), (1, 2), (2, 2), (3, 3), (3, None)]
        for points in itertools.product(cases, repeat=5):
            prices, bounds = zip(*points)
            peak, count = trial.replay_cart(prices, bounds)
            expected = max((x for x in prices[:-1] if x is not None), default=None)
            self.assertEqual(peak, expected)
            self.assertTrue(2 <= count <= 5)
            for budget in range(4):
                current = prices[-1] is not None and prices[-1] <= budget
                self.assertEqual(
                    current and any(x is not None and x > budget for x in prices[:-1]),
                    current and peak is not None and peak > budget,
                )

    def test_retry(self):
        self.assertEqual(trial.replay_cart([3, None, 5, 5, 4], [3, 5, 5, 5, 4]), (5, 4))
        self.assertEqual(trial.replay_cart([3, None, 5, 5, 4], [None] * 5), (5, 5))
        self.assertEqual(trial.replay_cart([3, 4, 3], [3, 3, 3]), (3, 2))

    def test_adversarial_counts(self):
        r = trial.verified()
        self.assertEqual(sum(x["rows"] for x in r["sources"]), 7418799)
        self.assertEqual(r["daily_counts"].count(0), 7)
        s = r["strata"]
        for k in ("weekly", "daily", "full"):
            self.assertEqual(s[k]["pairs"], 0)
        for k in ("after_seven", "each_observation"):
            self.assertEqual(s[k]["observed"], s["quarter"]["observed"])
        self.assertEqual(s["quarter"]["records"], 388972)
        self.assertEqual(s["quarter"]["extra"], 23108)
        self.assertEqual(
            {k: row["misses"] for k, row in r["woo"].items() if row["misses"]},
            {"fee-04524-0": ["OW-B"]},
        )

    def test_shared_endpoints(self):
        pairs = {0: [4, 5, -1, 3, 5, 4], 1: [-1, 2, 3, 4, 1, 3]}
        self.assertEqual(
            trial.cohort(pairs, 0, 5, 2, deferred=True),
            {
                "pairs": 1,
                "windows": 2,
                "observed": 5,
                "rises": 5,
                "distinct": 5,
                "records": 5,
                "loose": 5,
                "opportunities": 2,
                "extra": 2,
                "returns": 1,
                "endpoints": 3,
            },
        )
        self.assertEqual(trial.cohort(pairs, 0, 5, 1, deferred=True)["records"], 5)

    def test_kit(self):
        raw = kit.bundle()
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(z.read("판매자.html"), kit.screen())
            self.assertIn("시작.ko.md", z.namelist())
            self.assertFalse(
                any(name.endswith("approved.csv") for name in z.namelist())
            )
            self.assertNotIn(b"href=", z.read("판매자.html"))
        self.assertEqual(kit.WEB.read_bytes(), kit.screen(raw))
        self.assertEqual(
            json.loads(json.dumps(kit.evidence()))["worlds"]["reserved"]["04524"][
                "OW-C"
            ],
            [99000, None, 100000],
        )
