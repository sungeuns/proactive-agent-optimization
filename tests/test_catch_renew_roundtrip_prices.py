"""Compare the streaming summary with a direct enumerator of daily price decreases."""

import itertools
import unittest

from optional import catch_renew_roundtrip_prices as trial


def direct(prices, limit):
    valid = [(i, x) for i, x in enumerate(prices) if x > 0]
    published = [
        (j, y, x > limit) for (_, x), (j, y) in itertools.pairwise(valid) if x > y
    ]
    options = [i for i, (_, y, _) in enumerate(published) if y <= limit]
    for idx in range(0, len(options), 2):
        i = options[idx]
        day, price, first = published[i]
        t, v = published[i - 1][:2] if i else valid[0]
        key = f"{int(v > limit)},{-1 if price < v else int(price > v)},{price * 20 // limit},{int(day >= t + 7)}"
        second = published[options[idx + 1]][2] if idx + 1 < len(options) else None
        yield key, int(first) + (4 if second is None else 2 * int(second))


class TestPrices(unittest.TestCase):
    def test_sparse_series(self):
        for suffix in itertools.product((-1, 4, 5, 6, 7), repeat=6):
            seq = [5, *suffix]
            self.assertEqual(list(trial.pairs(seq, 0, 5)), list(direct(seq, 5)))

    def test_no_access_to_unseen_rise(self):
        a = list(trial.pairs([100, 102, 99, 98], 0, 100))
        b = list(trial.pairs([100, 99, 102, 98], 0, 100))
        self.assertEqual(a[0][0], b[0][0])
        self.assertEqual((a[0][1], b[0][1]), (1, 2))
        self.assertEqual(
            list(trial.pairs([100, 110, 105] + [-1] * 6 + [99], 0, 100)),
            [("1,-1,19,1", 5)],
        )

    def test_single_offer_and_minimum(self):
        train = {
            "x": [0, 0, 29, 0, 0, 0],
            "z": [0, 0, 30, 0, 0, 0],
            "t": [0, 4, 15, 0, 0, 11],
        }
        self.assertEqual(trial.model(train), ["z"])
        s = trial.score(train, ["z"])
        self.assertEqual(s["arms"]["prior"]["hits"], 89)
        self.assertEqual(s["arms"]["learned"]["hits"], 45)
        self.assertEqual(s["arms"]["second"]["requests"], 78)

    def test_source_and_reports(self):
        doc = trial.verified()
        self.assertEqual(trial.summary(doc, trial.PERIODS)["episodes"], 453338)
        doc["data"][trial.PERIODS[-1]]["arms"]["prior"]["hits"] += 1
        with self.assertRaises(ValueError):
            trial.audit(doc)

    def test_registration_and_boundaries(self):
        prices = [100] + [-1] * 6 + [95, 95, 94, 96, 93, 96, 95]
        x = trial.collect({1: prices, 2: [100] * 21, 3: [-1] * 3})
        self.assertEqual(x["watches"], 1)
        s = trial.score(x["cells"], [])
        self.assertEqual(s["groups"]["back"], 1)
        self.assertEqual(s["groups"]["single_yes"], 1)
        self.assertEqual(s["arms"]["prior"]["hits"], 2)
