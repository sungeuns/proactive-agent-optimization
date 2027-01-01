"""Same-facts encoding and signal-loss counterexamples."""

import unittest
from copy import deepcopy

from optional import lantern_latch_pulse_spare_ab as ab


class MatchedChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = ab.read()
        cls.model = ab.f.read()["model"]

    def test_independent_months_and_limits(self):
        data = ab.totals(self.doc)
        self.assertEqual(
            (data["groups"], data["episodes"], data["oracle_found"]),
            (3561, 19603, 19600),
        )
        self.assertEqual(ab.matched(data), (308, 1728459, "spread13"))
        self.assertEqual(ab.matched(data, "with64"), (722, 5210835, "spread11"))
        for keys, expected in (
            (("nov25",), (3561, 722, 793, 31, 31)),
            (("dec25",), (2731, 532, 558, 29, 22)),
        ):
            a = ab.totals(self.doc, keys)["arms"]
            self.assertEqual(
                tuple(
                    a[k]["missed"]
                    for k in ("fixed0", "spread8", "fixed8", "first", "learned")
                ),
                expected,
            )
        for fmt in ab.FORMATS:
            for timing, counts in zip(
                ab.TIMINGS,
                ((53, 53, 53), (329, 500, 295), (2337, 2788, 2291)),
                strict=True,
            ):
                misses = tuple(
                    data["arms"][f"{timing}_{kind}_{fmt}"]["missed"]
                    for kind in ab.EVIDENCE
                )
                self.assertEqual(misses, counts)

    def test_reentry_and_sustained_price_need_different_evidence(self):
        caps = (100,) * 10
        for low, expected in ((6, (True, False, True)), (8, (False, True, True))):
            # At 7 a first item re-enters next tick. A separate one falls at
            # 7 and remains low. At 8 their thresholds need opposite references.
            prev = 110 if low == 6 else 90
            before = 90 if low == 6 else 110
            rows = (
                [(prev,) * 10] * 6 + [(before,) * 10, (90,) * 10] + [(110,) * 10] * 17
            )
            for fmt in ab.FORMATS:
                for kind, hit in zip(ab.EVIDENCE, expected, strict=True):
                    frames = {}
                    for t in ab.policy.TICKS:
                        prior = rows[t - 2] if kind != "current" else None
                        by_format = {
                            name: cols
                            for name, cols, _ in ab.table(t, rows[t - 1], prior)
                        }
                        frames[t] = by_format[fmt]
                    times = ab.tries(frames, rows[4], caps, kind, (7,), self.model)
                    self.assertEqual(8 in times, hit)

    def test_byte_cost_includes_undelivered_signals(self):
        r = ab.totals(self.doc)["arms"]
        for kind in ab.EVIDENCE:
            for fmt in ab.FORMATS:
                n = r[f"all_{kind}_{fmt}"]["signal_bytes"]
                self.assertGreater(n, 0)
                for timing in ab.TIMINGS:
                    self.assertEqual(r[f"{timing}_{kind}_{fmt}"]["signal_bytes"], n)
        doc = deepcopy(self.doc)
        doc["panels"]["dec25"]["result"]["arms"]["burst_union_html"]["early"] -= 1
        with self.assertRaises(ValueError):
            ab.check(doc)
