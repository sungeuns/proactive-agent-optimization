"""Verify accounting for subscribers outside the price cap and proof recipients."""

import unittest
from collections import Counter
from itertools import combinations_with_replacement

from optional import catch_renew_dropwave_reach as r


class ReachTests(unittest.TestCase):
    def test_uninterested_see_price_only(self):
        v = Counter()
        r.policy(v, 0, [])
        r.policy(v, 31, [])
        self.assertEqual(
            (v["empty"], v["unwatched"], v["silentConnections"]), (2, 1, 31)
        )
        self.assertEqual(v["wavePush"], 0)
        self.assertEqual(r.transfer(v, "wave", (100, 60, 26)), (3100, 3100))

    def test_first_request_proof_at_nine(self):
        v = Counter()
        r.policy(v, 20, [4, 12, 13, 14, 23, 80])
        self.assertEqual((v["waveAsked"], v["waveSaved"], v["waveIdle"]), (2, 4, 14))
        self.assertEqual((v["plus10Asked"], v["plus50Asked"]), (4, 5))
        self.assertEqual(v["twoFrames"], 1)
        self.assertEqual(r.transfer(v, "wave", (0, 60, 26)), (360, 640))

    def test_all_arrivals_in_one_inflight_job(self):
        v = Counter()
        r.policy(v, 100, [0] * 100)
        self.assertEqual(v["waveSaved"], 0)
        self.assertEqual(v["waveIdle"], 0)
        self.assertEqual(r.transfer(v, "wave", (0, 146, 112)), (14600, 25800))

    def test_gates_do_not_use_future_eligible_count(self):
        for times in combinations_with_replacement((0, 8, 9, 19, 59, 300), 4):
            c = Counter()
            r.policy(c, 4, list(times))
            pending = sum(t - times[0] < 9 for t in times)
            self.assertEqual(c["waveSaved"], 4 - pending)
            self.assertEqual(c["twoFrames"], int(pending >= 2))
            self.assertEqual(c["fivePush"], 0)
            self.assertEqual(c["waveIdle"], 0)

    def test_calibration_from_control_rows(self):
        data = []
        for i in (10, 12, 14, 15, 16, 17, 19, 21, 28, 30, 32, 33, 34, 35, 37, 39):
            mode = "wave" if i in (12, 14, 16, 21, 28, 33, 35, 37) else "keep1000"
            n = 0 if i in (19, 21, 28, 30) else 1 if mode == "wave" else 4
            data.append(
                {
                    "shape": "x",
                    "mode": mode,
                    "rev": i,
                    "count": 100,
                    "requests": n,
                    "tx": 100,
                    "rx": 1000 + 17 * n + 500 * (mode == "wave" and n > 0),
                }
            )
        self.assertEqual(r.price(data, "x"), (11, 17, 5))
        data[0]["rx"] += 1
        with self.assertRaises(ValueError):
            r.price(data, "x")

    def test_frozen_and_inconsistent_signal(self):
        data = r.frozen()
        record = data["groups"]["cosmetics"]["10"]
        self.assertEqual(record["eligible"], 9395)
        self.assertEqual(record["waveFrames"], 5185)
        record["waveIdle"] += 1
        with self.assertRaises(ValueError):
            r.verify(data)
