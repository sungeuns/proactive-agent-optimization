"""Small-trace cross-checks independent of the archived panel reader."""

import unittest
from datetime import date, timedelta
from itertools import combinations, product

from optional import catch_renew_patchy as p


class PatchyTests(unittest.TestCase):
    def test_audit_archive(self):
        doc = p.verify()
        self.assertEqual(doc["counts"]["eligible"], 8352)
        self.assertEqual(doc["counts"]["unknown"], 20552)
        self.assertEqual(doc["counts"]["censored"], 24049)
        results = doc["scenarios"]
        allocation = results["sku25"]["allocation"]
        self.assertEqual(
            (
                allocation["reads"],
                allocation["known"]["timely"],
                allocation["blind"]["timely"],
            ),
            (929200, 133552, 108520),
        )
        for row in results.values():
            for run in row["calendars"].values():
                for name, arm in run["arms"].items():
                    if name != "undated":
                        self.assertEqual((arm["outside"], arm["changed"]), (0, 0))

    def test_corruption(self):
        for key in ("reads", "received", "usable"):
            doc = p.verify()
            doc["scenarios"]["sku25"]["calendars"]["two"][key] = -1
            with self.assertRaises(ValueError):
                p.validate(doc)
        doc = p.verify()
        doc["scenarios"]["mixed"]["allocation"]["known"]["timely_gain"] += 1
        with self.assertRaises(ValueError):
            p.validate(doc)

    def test_pre_enrollment_is_not_a_new_discount(self):
        values = (5, 5, 5)
        ledger = p.records(values, (-8, 5))
        choices, seen, useful = p.decide(values, (1, 2), (ledger[1], ledger[2]))
        self.assertEqual((seen, useful), (2, 0))
        self.assertEqual(choices, (None, None, None, (1, (-2, 8)), None))
        self.assertEqual(p.grade(choices[3], ledger, 0), (0, 0, 1, 0, 0, 1))
        self.assertEqual(p.records(values, (-8, 0, 5))[2], p.EMPTY)

    def test_stale_unit_wrong_either_way(self):
        # New normal 7 invalidates a choice of 8 even though the older price was 12.
        values = (10, -12, -7, 8)
        ledger = p.records(values, ())
        for visits, reports, wrong in [
            ((1, 3), (None, (2, 7)), 1),
            ((2, 3), ((1, 12), (1, 12)), 0),
        ]:
            chosen, _, _ = p.decide(values, visits, reports)
            self.assertIsNone(chosen[2])
            self.assertEqual(chosen[4], chosen[wrong])
            self.assertEqual(p.grade(chosen[wrong], ledger, 0), (0, 0, 1, 1, 1, 0))
        # If neither source saw the change, even 'latest' can be wrong.
        both = p.decide(values, (1, 3), (None, (1, 12)))[0]
        self.assertEqual(both[2], (3, (1, 12)))

    def test_no_retroactive_or_duplicate_decisions(self):
        values = (10, -12, 8, 6)
        with self.assertRaises(ValueError):
            p.decide(values, (1,), ((2, 12),))
        with self.assertRaises(ValueError):
            p.decide(values, (2, 1), (None, None))
        for second in (None, p.EMPTY, (-1, 15), (1, 12)):
            both, _, _ = p.decide(values, (2, 3), ((1, 12), second))
            self.assertEqual(both[0], (2, (1, 12)))
        second, _, _ = p.decide((10, -12, 11, 6), (2, 3), ((1, 12), None))
        self.assertEqual(second[0], (3, (1, 12)))

    def test_gaps_are_not_zero_prices(self):
        days = [date(2024, 1, 1) + timedelta(days=2 * i) for i in range(9)]
        panels = [{"a": 10, "b": 5} for _ in days]
        del panels[0]["a"]
        del panels[4]["b"]
        paths = p.extract(days, panels)
        self.assertEqual(sum(paths.values()), 1)
        self.assertEqual(next(iter(paths))[-1], ())

    def test_exhaustive_two_visit_reference(self):
        # Reconstruct each usable history by a backward search in the visible prefix.
        for tail in product((-12, -7, 8, 11), repeat=4):
            values = (10, *tail)
            ledger = p.records(values, ())
            for visits in combinations(range(1, 5), 2):
                for delay, missing in product((0, 2), (0, 1, 2)):
                    delivery = tuple(
                        None if missing == i else ledger.get(t - delay, p.EMPTY)
                        for i, t in enumerate(visits, 1)
                    )
                    choices = p.decide(values, visits, delivery)[0]
                    for arm in range(3):
                        expected = None
                        for i, when in enumerate(visits, 1):
                            visited = visits[:i]
                            seen = set(visited) if arm != 0 else set()
                            if arm != 1:
                                for j, t in enumerate(visited, 1):
                                    if j != missing:
                                        seen.update(range(1, t - delay + 1))
                            last = max((t for t in seen if values[t] < 0), default=0)
                            if (
                                last
                                and 0 < values[when] <= 10
                                and values[when] < -values[last]
                            ):
                                expected = (when, (last, -values[last]))
                                break
                        self.assertEqual(choices[arm], expected)
