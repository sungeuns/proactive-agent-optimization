"""Screen-only delay sensitivity, never counted as new observed displays."""

import unittest

from optional import catch_renew_dropline_reuse as reuse


class Margin(unittest.TestCase):
    def test_shift(self):
        primary = reuse.trial.frozen()
        self.assertEqual(
            list(reuse.headroom(primary).values()), [24, 24, 24, 24, 24, 24, 22, 18, 18]
        )
        data = reuse.summarize(reuse.frozen())
        self.assertEqual(
            [list(x["notice_with_extra_ms"].values()) for x in data],
            [
                [13, 10, 10, 6, 4, 1, 0, 0, 0],
                [30, 30, 28, 20, 14, 12, 10, 5, 0],
                [30, 30, 24, 20, 16, 12, 10, 5, 0],
                [14, 10, 8, 5, 5, 2, 0, 0, 0],
            ],
        )
        for bad in (-1, True, 1.5):
            with self.assertRaises(ValueError):
                reuse.headroom(primary, [bad])

    def test_ties(self):
        example = {
            "cap": 1,
            "frames": [
                {"amount": 2},
                {"amount": 1, "rev": 1, "end": 10},
                {"amount": 2, "begin": 2000},
            ],
            "checks": [{"mode": "notice", "rev": 1, "paint": 100, "id": 1}] * 2,
            "quotes": [{"end": 90}],
        }
        self.assertEqual(reuse.headroom(example, (989, 990)), {989: 1, 990: 0})
        example["frames"][2]["begin"] = 101
        self.assertEqual(reuse.headroom(example, (0, 1)), {0: 1, 1: 0})
