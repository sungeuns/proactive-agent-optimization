import hashlib
import json
import unittest
from collections import Counter
from itertools import product

from optional import basket_history as h


class BasketHistory(unittest.TestCase):
    def test_observations(self):
        raw = h.RESULT.read_bytes()
        self.assertEqual(
            hashlib.sha256(raw).hexdigest(),
            "ce40b85718fe1934edc8fd12873bfc58abc56ba5f47a227591c9f51925119872",
        )
        result = json.loads(raw)
        h.verify(result)
        nov = result["2026-11"]
        self.assertEqual(nov["source_rows"], 1912731)
        fixed = nov["cases"]["1000-fixed"]
        self.assertEqual(fixed["totals"]["up"], 79)
        self.assertEqual(fixed["route"]["plain"], 558)
        move = nov["cases"]["1000-drift"]
        self.assertEqual(
            [move["totals"][k] for k in ("first", "up", "same", "down", "gap")],
            [17276, 296, 1552, 13472, 1956],
        )
        self.assertEqual(nov["follow"]["9"]["week"]["first"], 15548)
        nov["cases"]["1000-drift"]["totals"]["first"] += 1
        with self.assertRaises(ValueError):
            h.verify(result)

    def test_increase_preserves_lower_total(self):
        self.assertEqual(h.quotes(980, 1000, False), (1180, 1082))
        self.assertEqual(h.quotes(1000, 1000, False), (1000, 1100))
        self.assertEqual(h.walk([980, 1000], 1000, False)[:4], (1, "up", "plain", True))
        self.assertEqual(
            h.walk([1000] * 10, 1000, True)[:4], (9, "same", "coupon", True)
        )

    def test_no_imputation_and_no_false_success(self):
        trace = (1000, 0, 0, 1000, 0, 998, 0, 999, 0, 1000, 0, 1000)
        first, kind, _, _, _, _, results = h.walk(trace, 1000, True)
        self.assertEqual((first, kind), (9, "gap"))
        self.assertEqual(results[h.METHODS.index("price_only")][:2], (3, 0))
        self.assertEqual(results[h.METHODS.index("delayed")][:2], (1, 11))
        self.assertEqual(results[h.METHODS.index("current")][:2], (1, 9))

    def test_realistic_budget_and_batch_boundary(self):
        a = tuple([1000] * 17)
        b = tuple([1100] + [500] * 16)
        mixed = h.score([Counter({a: 100, b: 1}), Counter({a: 1})], 1000, False)
        self.assertEqual(mixed["totals"]["full_joint_batches"], 33)
        self.assertEqual(mixed["totals"]["registration_batches"], 3)
        self.assertEqual(mixed["methods"]["current"][1]["quotes"], 1)

    def test_price_paths_against_independent_cents(self):
        def oracle(p, old):
            paid = (p * 9 + 9) // 10
            charge = lambda value: value + 200 * int(value < 1000)
            return min(charge(p), charge(paid) if old else charge(p) - (p - paid))

        for start in (980, 1000, 1050, 1100, 1300):
            for trail in product((0, 900, 980, 1000, 1050, 1111, 1300), repeat=3):
                line = (start,) + (0,) * 7 + trail
                for drift in (True, False):
                    times = [
                        i
                        for i, p in enumerate(line)
                        if i
                        and p
                        and 20 * oracle(p, not drift or i < 9)
                        <= 19 * oracle(start, True)
                    ]
                    original = h.walk(line, 1000, drift)
                    self.assertEqual(original[0], min(times, default=0))
                    self.assertEqual(
                        original[-1][-1][:2], (int(bool(times)), min(times, default=0))
                    )

    def test_hidden_rule_probes_stop(self):
        self.assertEqual(h.schedule([1000] * 17, 1000, 7), [(1, False), (8, False)])
        self.assertEqual(
            h.schedule([1000] * 10 + [500] * 7, 1000, 7),
            [(1, False), (8, False), (10, True)],
        )
        self.assertEqual(
            h.schedule([1000] * 10 + [500] * 7, 1000, 1),
            [(1, False), (2, False), (10, True)],
        )
