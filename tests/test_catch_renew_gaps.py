"""Small complete enumeration and offline aggregate checks."""

import itertools
import unittest
from unittest.mock import patch

from optional import catch_renew_gaps as g


class Gaps(unittest.TestCase):
    def test_enumerate_safe_decisions(self):
        seq = list(itertools.product((100, 200), repeat=6))
        for prices, fees in itertools.product(seq, repeat=2):
            total = [a + b for a, b in zip(prices, fees, strict=True)]
            truth = total[-1] <= total[0] and any(v > total[0] for v in total[1:-1])
            for phase in range(4):
                actual, _, retained, scores = g.evaluate(prices, fees, phase)
                self.assertEqual(truth, actual)
                self.assertEqual(truth, "total_peak" in retained)
                for b, (selected, query) in scores.items():
                    seen = {0, 5, phase + 1}
                    if b == "2":
                        seen.add(1 + (phase + 2) % 4)
                    lower = total[-1] <= total[0] and any(
                        total[k] > total[0] for k in seen
                    )
                    self.assertEqual("direct" in selected, lower)
                    covered = set(seen)
                    for i in range(6):
                        for j in seen:
                            l, r = sorted((i, j))
                            if len(set(fees[l : r + 1])) == 1:
                                covered.add(i)
                    inferred = total[-1] <= total[0] and any(
                        (total[i] if i in covered else prices[i]) > total[0]
                        for i in range(1, 5)
                    )
                    self.assertEqual(inferred, "epoch" in selected)
                    if query is not None:
                        self.assertNotIn(query, covered)
                        self.assertFalse(inferred)
                        covered.add(query)
                    self.assertEqual(
                        "repair" in selected,
                        total[-1] <= total[0]
                        and any(total[k] > total[0] for k in covered),
                    )
                    if not truth:
                        self.assertTrue(set(g.SAFE).isdisjoint(selected | retained))
                    _, hit, unknown = g.extras(
                        prices, fees, phase, int(b), selected, query
                    )
                    self.assertTrue(truth or not hit)
                    self.assertTrue(not truth or "repair" in selected or unknown)

    def test_indistinguishable_after_one_read(self):
        prices = (100,) * 6
        traces = [(200, 200, v, 0, 200, 200) for v in (100, 300)]
        self.assertEqual(g.tariff_ids(traces[0]), g.tariff_ids(traces[1]))
        decisions = []
        for fees in traces:
            truth, _, _, scores = g.evaluate(prices, fees, 0)
            kept, query = scores["1"]
            self.assertEqual(query, 3)
            self.assertNotIn("repair", kept)
            self.assertTrue(g.extras(prices, fees, 0, 1, kept, query)[2])
            decisions.append(truth)
        self.assertEqual(decisions, [False, True])

    def test_offset_and_conflicting_fee_evidence(self):
        prices = [100, 300, 100, 100, 100, 100]
        fees = [200, 0, 200, 200, 200, 200]
        truth, _, retained, scores = g.evaluate(prices, fees, 1)
        self.assertFalse(truth)
        self.assertEqual(retained, {"current", "lag"})
        self.assertIn("separate", scores["1"][0])
        with self.assertRaises(ValueError):
            g.sparse(prices, {0: 200, 1: 0, 5: 200}, [0] * 6, 0, 1)
        with self.assertRaises(ValueError):
            g.evaluate(prices, [301] * 6, 0)

    def test_parse_and_choose(self):
        r = {
            "productId": "7",
            "store": 1002,
            "timestamp": 15,
            "price": 7,
            "isAvailable": True,
            "inStoreAvailabilityInfo": None,
            "multiBuyPriceInfo": None,
            "memberPriceInfo": None,
            "promotionInfo": None,
            "wasPrice": None,
        }
        tables, n = g.parse([g.encode(r), g.encode(r), g.encode({**r, "store": 1003})])
        self.assertEqual(n, 1)
        self.assertEqual(tables, {1002: {}, 1003: {"7": (7, 15)}})
        self.assertEqual(
            g.select(
                [{"usable": {"1": 500, "2": 600}}, {"usable": {"1": 505, "2": 480}}]
            ),
            "1",
        )
        with self.assertRaises(ValueError):
            g.filename("../x")

    def test_natural_gaps(self):
        panels = []
        for t in range(6):
            table = {
                str(k): (110 if k == 1 and t == 1 else 100, 100 + t)
                for k in range(1, 7)
            }
            if t == 2:
                del table["1"], table["2"]
                table["4"] = (120, 99)
            if t == 5:
                del table["3"]
                table["5"] = (120, 105)
            panels.append(({"usable": {"1002": len(table)}}, {1002: table}))
        with patch.object(g, "load", side_effect=panels):
            d = g.market(list(range(6)))
        self.assertEqual(
            d["counts"],
            {
                "registered": 6,
                "missing_last": 1,
                "clock": 1,
                "gap": 2,
                "complete": 2,
                "changing": 1,
            },
        )
        s = d["scores"]["flat"]["counts"]
        self.assertEqual((s["gap_witness"], s["gap_unknown"], s["now_over"]), (1, 1, 1))

    def test_integrity(self):
        doc = g.verify()
        for sample in doc["samples"].values():
            scores = sample["scores"]
            self.assertEqual(
                scores["pulse"]["sparse"]["2"]["methods"]["repair"]["miss"], 0
            )
            self.assertGreater(
                scores["fast"]["sparse"]["2"]["methods"]["repair"]["miss"], 0
            )
        doc["samples"]["later"]["scores"]["pulse"]["counts"]["target"] += 1
        with self.assertRaises(ValueError):
            g.validate(doc)


if __name__ == "__main__":
    unittest.main()
