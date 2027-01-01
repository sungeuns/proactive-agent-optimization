"""No calls. Exhaustive tiny cases and checks against the frozen panel."""

import json
import unittest
from hashlib import sha256
from itertools import product

from optional import catch_renew_outbid_signal as study


class OutbidSignal(unittest.TestCase):
    def test_screening_and_routing_are_different(self):
        rows = study.report()
        study.review(rows, ((90, 10), (100, 10)), ((91, 8), (92, 10)))
        self.assertEqual(rows["memory/predicted"]["missedSkip"], 1)
        self.assertEqual(rows["memory/floor"]["hitA"], 1)
        self.assertEqual(rows["bits"]["hitA"], 1)

        rows = study.report()
        study.review(rows, ((90, 10), (100, 10)), ((88, 12), (89, 10)))
        self.assertEqual(rows["memory/floor"]["missedChoice"], 1)
        self.assertEqual(rows["bits"]["hitB"], 1)
        self.assertEqual(rows["down"]["missedChoice"], 1)

    def test_flags_cannot_resolve_two_unknown_totals(self):
        first = ((90, 10), (100, 10))
        x = ((80, 22), (81, 9))
        y = ((80, 9), (81, 22))
        for now in (x, y):
            self.assertEqual(dict(study.choices(first, now))["bits"], 0)
        rows = study.report()
        for now in (x, y):
            study.review(rows, first, now)
        self.assertEqual(rows["bits"]["missedChoice"], 1)
        self.assertEqual(rows["both/predicted"]["hits"], 2)

    def test_cheaper_than_registration_may_not_be_cheapest(self):
        rows = study.report()
        study.review(rows, ((90, 10), (100, 10)), ((89, 10), (81, 1)))
        self.assertEqual(rows["bits"]["hitA"], 1)
        self.assertEqual(rows["bits"]["extraCents"], 17)
        self.assertEqual(rows["both/predicted"]["hitB"], 1)

    def test_small_grid(self):
        for old_a, old_b, a, b, f, g in product(
            range(3), range(3), range(2, 7), range(2, 7), range(4), range(4)
        ):
            first = ((5 - old_a, old_a), (6 - old_b, old_b))
            now = ((a, f), (b, g))
            out = dict(study.choices(first, now))
            possible = min(a + f, b + g) < 5
            for mode in ("price", "memory", "A", "B", "both"):
                self.assertFalse(possible and out[mode + "/floor"] is None)
            for mode in study.FLAGS:
                self.assertFalse(possible and out[mode] is None)
            if possible:
                for policy in ("knownA", "knownB", "both/predicted"):
                    self.assertLess(sum(now[out[policy]]), 5)
                if f == old_a or g == old_b:
                    self.assertLess(sum(now[out["bits"]]), 5)
            self.assertEqual(out["both/predicted"] is not None, possible)
        with self.assertRaises(ValueError):
            dict(study.choices(((9, 1), (10, 2)), ((8, -1), (10, 1))))

    def test_frozen(self):
        raw = study.OUT.read_bytes()
        self.assertEqual(sha256(raw).hexdigest(), study.PIN)
        data = json.loads(raw)
        study.validate(data)
        self.assertEqual(data["policies"]["bits"]["hits"], 2330)
        self.assertEqual(data["policies"]["memory/predicted"]["hits"], 2312)
        data["policies"]["bits"]["checks"] += 1
        with self.assertRaises(ValueError):
            study.validate(data)


if __name__ == "__main__":
    unittest.main()
