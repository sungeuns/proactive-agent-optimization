"""Availability, tie handling and attribution when one seller provides more history."""

import json
import unittest
from hashlib import sha256
from itertools import product

from optional import catch_renew_rival_gain as gain


class RivalAdoption(unittest.TestCase):
    def test_measured_evidence(self):
        raw = gain.OUT.read_bytes()
        self.assertEqual(sha256(raw).hexdigest(), gain.PIN)
        data = json.loads(raw)
        gain.validate(data, gain.evidence())

    def test_same_hour_matters(self):
        data = gain.report()
        gain.update(data, [(10, 10), (11, 9), (9, 11)] + [(10, 10)] * 5, 10)
        self.assertEqual(data["population"]["falsePeaks"], 1)
        self.assertEqual(data["population"]["targets"], 0)
        self.assertFalse(
            any(gain.count(tab, *gain.CLASSES) for tab in data["rules"].values())
        )

    def test_latest_price_and_peak_are_different_proofs(self):
        over, summary = gain.proof((10, 22, 22, 12, 10, 19, 10), 10)
        self.assertEqual(over, {1, 2, 3, 5})
        self.assertEqual(summary["peak"], {2})
        self.assertEqual(summary["peakRun"], {1, 2})
        self.assertEqual(summary["lastRun"], {5})
        self.assertEqual(summary["last"], {5})
        self.assertEqual(summary["midpoint"], {3})
        self.assertEqual(summary["previous"], set())

    def test_upgrading_a_can_name_b(self):
        case = gain.report()
        rows = [(8, 10), (11, 11), (12, 8)] + [(9, 9)] * 4 + [(10, 9)]
        gain.update(case, rows, 10)
        self.assertEqual(case["rules"]["peak"]["onlyA"]["B"], 1)
        self.assertEqual(case["rules"]["last"]["onlyA"]["B"], 1)
        self.assertEqual(case["rules"]["lastRun"]["proven"]["B"], 1)
        self.assertEqual(case["rules"]["previous"]["joint"]["B"], 1)

    def test_today_tie_or_no_affordable_offer(self):
        case = gain.report()
        gain.update(case, [(8, 9)] + [(11, 12)] * 6 + [(10, 10)], 10)
        gain.update(case, [(8, 9)] + [(11, 12)] * 7, 10)
        self.assertEqual(case["population"]["reviews"], 2)
        self.assertEqual(case["population"]["eligibleNow"], 1)
        self.assertEqual(case["rules"]["previous"]["proven"]["tie"], 1)

    def test_all_short_histories(self):
        for middle in product(((9, 10), (12, 10), (9, 11), (12, 11)), repeat=6):
            rows = [(9, 10), *middle, (9, 10)]
            d = gain.report()
            gain.update(d, rows, 10)
            measured = any(min(quote) > 10 for quote in middle)
            self.assertEqual(bool(d["population"]["targets"]), measured)
            for rule, table in d["rules"].items():
                masks = []
                for values in zip(*rows[:-1], strict=True):
                    high = {i for i, v in enumerate(values) if v > 10}
                    visible = {0, 6}
                    if rule == "start":
                        visible = {0}
                    elif rule == "midpoint":
                        visible.add(3)
                    elif rule in ("peak", "last", "peakRun", "lastRun") and high:
                        end = max(high)
                        visible.add(end)
                        if rule in ("peakRun", "lastRun"):
                            while end - 1 in high:
                                end -= 1
                                visible.add(end)
                    masks.append((visible & high, high))
                for i, j, classes in [
                    (0, 0, ("proven",)),
                    (1, 0, ("proven", "onlyA", "either")),
                    (0, 1, ("proven", "onlyB", "either")),
                    (1, 1, gain.CLASSES),
                ]:
                    expected = int(bool(masks[0][i] & masks[1][j]))
                    self.assertEqual(gain.count(table, *classes), expected)

    def test_disjoint_proofs_and_illegal_disclosures(self):
        self.assertEqual(gain.classify({1, 2}, {1, 2}, {1}, {2}), "either")
        self.assertEqual(gain.classify({1, 2}, {1, 2}, {1}, {1}), "proven")
        self.assertEqual(gain.classify({1, 2}, {1, 2}, set(), set()), "joint")
        with self.assertRaises(ValueError):
            gain.classify({1}, {1}, {1}, {2})

    def test_tampered_counts(self):
        for route in [
            ("higher", "distinct", "population", "reviews"),
            ("higher", "tied", "rules", "peak", "onlyB", "tie"),
            ("lower", "distinct", "rules", "peakRun", "joint", "A"),
            ("premium", "distinct", "rules", "lastRun", "proven", "A"),
        ]:
            evidence = json.loads(gain.OUT.read_bytes())
            node = evidence["cases"]
            for k in route[:-1]:
                node = node[k]
            node[route[-1]] += 1
            with self.assertRaises(ValueError):
                gain.validate(evidence, gain.evidence())


if __name__ == "__main__":
    unittest.main()
