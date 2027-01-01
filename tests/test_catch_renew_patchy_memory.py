"""Check balanced assignment and isolate what a historical support bit can add."""

import unittest
from collections import Counter
from datetime import date, timedelta
from itertools import product

from optional import catch_renew_patchy_memory as m


class MemoryTests(unittest.TestCase):
    def test_every_item_pays_the_same_bill(self):
        for seen, shifted, bucket in product((False, True), (False, True), range(4)):
            rows = m.assignments(seen, shifted, bucket)
            self.assertEqual(sum(rows.values()), 16)
            for arm in range(3):
                self.assertEqual(sum((1 + r[arm]) * n for r, n in rows.items()), 20)
            for (blocked, remember, blind), n in rows.items():
                self.assertGreater(n, 0)
                if not seen:
                    self.assertEqual(remember, blind)
                elif not shifted:
                    self.assertEqual(remember, blocked)
                else:
                    self.assertFalse(remember and blocked)

    def test_unknown_training_never_uses_test_data(self):
        days = [date(2024, 5, 15) + timedelta(days=i * 2) for i in range(8)]
        panels = [
            {"a": v, "b": v, "c": v} for v in (10, -12, -12, -12, -12, 10, 10, 10)
        ]
        del panels[4]["c"]
        census, paths = m.extract(days, panels, {"a"})
        self.assertEqual(census["seen"]["eligible"], 1)
        self.assertEqual(census["unknown"]["eligible"], 1)
        self.assertEqual(census["unknown"]["unknown"], 1)
        self.assertEqual(sum(paths.values()), 2)

    def test_one_known_and_one_cold_item(self):
        # One late visit works with support. An earlier direct normal works without it.
        slots = {"one": [[2]], "two": [[1, 2]]}
        paths = Counter({(k, (1, False), 0, (5, -9, 4)): 1 for k in m.STRATA})
        scores = m.score(paths, slots, 2)
        for case, expected in (("stable", 29), ("partial", 29), ("swap", 25)):
            row = scores[case]
            self.assertEqual(row["memory"]["timely"], expected)
            self.assertEqual(row["known"]["timely"], 32)
            self.assertEqual(row["blind"]["timely"], 26)

    def test_frozen_archive(self):
        doc = m.verify()
        self.assertEqual(doc["strata"]["seen"]["eligible"], 8179)
        self.assertEqual(doc["strata"]["unknown"]["eligible"], 173)
        self.assertEqual(doc["scenarios"]["stable"]["known"]["timely_gain"], 519)
        self.assertEqual(doc["scenarios"]["swap"]["known"]["timely_loss"], 12)
        doc["scenarios"]["partial"]["known"]["outside"] += 1
        with self.assertRaises(ValueError):
            m.validate(doc)
