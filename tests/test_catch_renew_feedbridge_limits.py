"""Independent interval and read-budget checks for synthetic FeedBridge traces."""

import unittest
from unittest.mock import patch

from optional import catch_renew_feedbridge_limits as lab

# At seconds not in these ranges, the basket exceeds the local cap.
LOW = {
    "reentry": (range(6, 10), range(14, 19)),
    "redundant": (range(2, 6), range(12, 16)),
    "unlisted": (range(3, 6),),
    "plain": (range(6, 9),),
    "noise": (range(6, 9),),
}


class Limits(unittest.TestCase):
    def test_independent_oracle_and_budget(self):
        for scenario, runs in LOW.items():
            for phase in range(10):
                for delay in range(4):
                    result = lab.simulate(scenario, phase, delay)
                    self.assertEqual(result["entries"], [r.start for r in runs])
                    for r in result["methods"].values():
                        reads = r["reads"]
                        self.assertEqual(reads, sorted(set(reads)))
                        self.assertTrue(all(0 <= t < 20 for t in reads))
                        for start in (phase - 10, phase, phase + 10):
                            self.assertLessEqual(
                                sum(start <= t < start + 10 for t in reads), 2
                            )
                        hit = []
                        last = -1
                        for t in reads:
                            if not any(last in window for window in runs):
                                hit.extend(w.start for w in runs if t in w)
                            last = t
                        self.assertEqual(r["hits"], hit)

    def test_one_active_id_and_return_below_budget(self):
        m = lab.simulate("reentry")["methods"]
        self.assertEqual(m["direct"], {"reads": [6, 10, 14], "hits": [6, 14]})
        for k in ("reserve", "paired"):
            self.assertEqual(m[k], {"reads": [6, 19], "hits": [6]})

    def test_unrelated_save_alone_burns_both_checks(self):
        baseline = lab.simulate("plain")["methods"]
        noisy = lab.simulate("noise")["methods"]
        self.assertEqual(noisy["paired"], {"reads": [1, 3], "hits": []})
        for key in ("direct", "reserve"):
            self.assertEqual(noisy[key], baseline[key])
            self.assertEqual(noisy[key], baseline["paired"])

    def test_same_arrivals_cannot_predict_unseen_prices(self):
        # The first save and retry are identical with and without a true discount.
        self.assertEqual(
            lab.simulate("unlisted")["methods"]["paired"]["reads"][:2], [1, 3]
        )
        with patch.dict(lab.TRUTH, {"unlisted": ()}):
            self.assertEqual(
                lab.simulate("unlisted")["methods"]["paired"],
                {"reads": [1, 3], "hits": []},
            )
            with self.assertRaises(ValueError):
                lab.compute()

    def test_positive_controls(self):
        results = lab.compute()
        self.assertEqual(results["redundant"]["methods"]["reserve"]["wins"], 24)
        self.assertEqual(results["unlisted"]["methods"]["paired"]["wins"], 40)
        self.assertEqual(results["noise"]["methods"]["paired"]["losses"], 18)
        self.assertEqual(results["reentry"]["methods"]["reserve"]["losses"], 37)
