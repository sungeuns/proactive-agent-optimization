"""Audit exact-minimum checking with unknown, unchanged, and coarsened fees."""

import unittest
from hashlib import sha256
from itertools import product

from optional import catch_renew_twins_coverage as cover


class TwinsCoverage(unittest.TestCase):
    def test_equal_after_gap(self):
        start = ((90, 10), (100, 10))
        row = cover.empty()
        cover.review(row, start, ((89, 10), (91, 10)), (True, False), (False, True))
        self.assertEqual(row["policies"]["EE"], [1, 0, 1, 0, 1, 0])
        self.assertEqual(row["policies"]["RR"], [2, 1, 1, 1, 1, 0])
        self.assertEqual(row["policies"]["XX"], row["policies"]["EE"])

    def test_failed_both_carts_do_not_make_a_hit(self):
        for a, b in ((101, 110), (110, 101), (100, 100)):
            for tie in (True, False):
                self.assertEqual(
                    cover.order((80, False), (80, False), a, b, 100, tie), (3, 0)
                )

    def test_asymmetric_knowledge(self):
        row = cover.empty()
        cover.review(
            row,
            ((88, 12), (96, 10)),
            ((85, 12), (92, 7)),
            (False, True),
            (False, False),
        )
        self.assertEqual(row["policies"]["EX"], [1, 0, 1, 0, 1, 0])
        self.assertEqual(row["policies"]["XE"], [2, 1, 1, 1, 1, 0])
        self.assertEqual(row["policies"]["EE"], [2, 1, 1, 1, 1, 0])

    def test_bands_remain_valid_at_boundaries(self):
        for f in (0, 1, 24, 25, 26, 99, 100, 101):
            for old in (0, 1, 25, 100):
                hints = cover.bounds((50, old), (80, f), True)
                for floor, exact in hints.values():
                    self.assertLessEqual(floor, 80 + f)
                    if exact:
                        self.assertEqual(floor, 80 + f)
                if f > 0 and old == 0:
                    self.assertEqual(hints["changedZero"], (81, False))
                self.assertEqual(hints["quarter"], (80 + (f // 25) * 25, False))

    def test_all_rules_against_tiny_cart_oracle(self):
        for a, b, f, g, old_a, old_b in product(
            range(7, 12), range(7, 12), range(5), range(5), range(3), range(3)
        ):
            row = cover.empty()
            start = ((10 - old_a, old_a), (11 - old_b, old_b))
            now = ((a, f), (b, g))
            cover.review(row, start, now, (old_a != f, old_b != g), (True, False))
            cheap = min(a + f, b + g)
            for key, (calls, second, sa, sb, ha, hb) in row["policies"].items():
                self.assertEqual(sa + sb, calls)
                self.assertEqual(second, int(calls == 2))
                self.assertEqual(ha + hb, int(cheap < 10))
                if ha or hb:
                    self.assertEqual(a + f if ha else b + g, cheap)
                if key == "XX":
                    self.assertEqual(calls, int(cheap < 10))

    def test_pinned_stream(self):
        raw = cover.OUT.read_bytes()
        self.assertEqual(sha256(raw).hexdigest(), cover.PIN)
        data = cover.json.loads(raw)
        cover.validate(data)
        data["panels"]["1"]["matched"]["7"]["complete"]["policies"]["EE"]["checks"] += 1
        with self.assertRaises(ValueError):
            cover.validate(data)


if __name__ == "__main__":
    unittest.main()
