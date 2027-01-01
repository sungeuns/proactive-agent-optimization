"""Recheck retailer rank, observation, rejection and tie handling without private rows."""

import itertools
import json
import unittest
from copy import deepcopy
from datetime import date
from fractions import Fraction

from optional import catch_renew_budget as study


def row(**changes):
    return study.Row(0, 0, 0, 0, 0, 1, 0, 0, 0, 0)._replace(**changes)


class PricePath(unittest.TestCase):
    def test_every_sparse_path_versus_last_regular(self):
        # 0 is a missing observation, 1 is discounted, 2 a low normal, 3 a high normal.
        for path in itertools.product(range(4), repeat=3):

            def bits(values, path=path):
                return sum(1 << i for i, n in enumerate(path) if n in values)

            x = row(normal=bits((2, 3)), higher=bits((3,)), missing=bits((0,)))
            for name, indices in (
                ("archive", (0, 1, 2)),
                ("record", (0, 1, 2)),
                ("after", (0,)),
                ("two", (0, 2)),
            ):
                normals = [path[i] for i in indices if path[i] > 1]
                expected = bool(normals and normals[-1] == 3)
                self.assertEqual(study.candidate(name, x), expected)
            if not all(path):
                self.assertIsNone(x.truth)
            else:
                last_normal = next((n for n in reversed(path) if n > 1), None)
                self.assertEqual(x.truth, last_normal == 3)
            for stop in (False, True):
                seen = []
                for n in reversed(path):
                    seen.append(n)
                    if n > 1 or not n and stop:
                        break
                self.assertEqual(
                    study.backwards([x], 1, stop),
                    ([0] if seen[-1] == 3 else [], len(seen), 1),
                )

    def test_gap_hides_contrary_later_price(self):
        earlier = row(normal=1, higher=1, missing=2)
        self.assertEqual(study.backwards([earlier], 1, False), ([0], 3, 1))
        self.assertEqual(study.backwards([earlier], 1, True), ([], 2, 1))
        latest = earlier._replace(normal=5, higher=1)
        self.assertEqual(study.backwards([latest], 1, False), ([], 1, 1))

    def test_no_unobserved_price_in_two_probe_decision(self):
        # October, then December. The intervening November quote changes truth only.
        x = row(normal=1, higher=1)
        y = x._replace(normal=3)
        self.assertNotEqual(x.truth, y.truth)
        self.assertTrue(all(study.candidate("two", r) for r in (x, y)))
        self.assertEqual(study.order("two", x), study.order("two", y))

    def test_expiry_cost_counts_appearances_not_ultimate_eligibility(self):
        q = {"cost": [[0, 0, 2], [0, 1, 3], [0, 2, 1], [0, 3, 4]], "rows": []}
        self.assertEqual(study.summarize(q, "metro", "after", (4,))["4"]["reads"], 8)
        self.assertEqual(study.summarize(q, "metro", "two", (4,))["4"]["reads"], 14)
        self.assertEqual(study.summarize(q, "metro", "archive", (4,))["4"]["reads"], 30)

    def test_scope_and_availability(self):
        q = {
            "cost": [[i, 1, 1] for i in range(4)],
            "rows": [row(group=i, normal=2, higher=2) for i in range(4)],
        }
        x = study.summarize(q, "metro", "q2:two", (4,))["4"]
        self.assertEqual((x["checks"], x["reads"], x["provided"]), (2, 4, 2))
        y = study.summarize(q, "delhaize", "except_delhaize:hold", (4,))["4"]
        self.assertEqual((y["checks"], y["provided"]), (0, 0))

    def test_distinct_regular_histories_same_current_rank(self):
        x = row(group=1, due=1, price=2, discount=3, today=1)
        y = x._replace(group=2, missing=2, normal=1, higher=1, first=0, changed=1)
        for method in ("price", "expiry", "discount"):
            self.assertEqual(study.order(method, x), study.order(method, y))
            self.assertEqual(study.candidate(method, x), study.candidate(method, y))

    def test_equal_discounts_do_not_depend_on_float_rounding(self):
        p = study.lab.Price(10000, 3333, date(2026, 12, 1), date(2026, 12, 29), "x")
        q = p._replace(regular=30000, unit=9999)
        self.assertEqual(study.discount(p), Fraction(6667, 10000))
        self.assertEqual(study.discount(p), study.discount(q))
        self.assertGreater(study.discount(q._replace(unit=9998)), study.discount(p))

    def test_exact_bounds_for_mixed_boundary(self):
        tie = [row(), row(normal=1, higher=1), row(missing=1), row(normal=2, higher=2)]
        before = row(normal=1, higher=1)
        after = row(price=2, normal=4, higher=4)
        for cap in range(1, 7):
            scores = []
            for order in itertools.permutations(tie):
                pool = [before] + [v._replace(price=1) for v in order] + [after]
                s = study.score(pool, "expiry", cap)
                self.assertEqual(s["hits"] + s["unknown"] + s["outside"], s["checks"])
                scores.append(s)
            self.assertEqual(
                {s["low"] for s in scores}, {min(s["hits"] for s in scores)}
            )
            self.assertEqual(
                {s["high"] for s in scores}, {max(s["hits"] for s in scores)}
            )

    def test_selective_reading_stops_at_cap(self):
        x = row(normal=4, higher=4)
        self.assertEqual(study.backwards([row(), x, x], 1, True), ([1], 4, 2))
        self.assertEqual(study.backwards([row(), x, x], 0, True), ([], 0, 0))


class RetailReplay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = json.loads(study.FILE.read_bytes())
        cls.r = study.verify(cls.doc)

    def test_prior_totals_and_incomplete_cases(self):
        d = self.r["by_chain"]
        self.assertEqual(
            tuple(
                sum(x[k] for x in d.values())
                for k in ("scopes", "enrolled", "active", "complete", "eligible")
            ),
            (10, 7500, 2717, 1641, 1567),
        )
        self.assertEqual(d["univerexport"]["complete"], 0)
        self.assertEqual(self.doc["alternate"]["by_chain"]["complete"], 1067)
        self.assertEqual(self.doc["alternate"]["ceiling"]["4"], 40)

    def test_prespecified_four_within_format(self):
        scores = self.r["baseline"]
        self.assertEqual(self.r["ceiling"]["4"], 28)
        for name, expected in (
            ("expiry", (24, 2, 14)),
            ("price", (26, 2, 12)),
            ("discount", (26, 1, 13)),
            ("changed", (24, 1, 14)),
            ("after", (27, 0, 0)),
            ("two", (28, 0, 0)),
            ("archive", (28, 0, 0)),
        ):
            s = scores[name]["4"]
            self.assertEqual((s["hits"], s["outside"], s["unknown"]), expected)
            self.assertEqual(s["low"], s["high"])

    def test_monotonic_hits_under_expanding_caps(self):
        for scene in self.r["baseline"].values():
            previous = 0
            for cap in study.CAPS:
                k = str(cap) if cap else "open"
                s = scene[k]
                self.assertTrue(previous <= s["hits"] <= self.r["ceiling"][k])
                self.assertTrue(s["low"] <= s["hits"] <= s["high"])
                self.assertEqual(s["hits"] + s["unknown"] + s["outside"], s["checks"])
                previous = s["hits"]

    def test_clustered_gaps_and_backstop(self):
        arms = self.r["arms"]
        self.assertEqual(arms["q2:hold"]["4"]["hits"], 25)
        self.assertEqual(arms["except_delhaize:hold"]["4"]["hits"], 8)
        for coverage in study.COVERAGE:
            hold = arms[coverage + ":hold"]["4"]
            backstop = arms[coverage + ":two"]["4"]
            self.assertEqual(hold["provided"], backstop["provided"])
            self.assertEqual(backstop["hits"], 28)
            self.assertLessEqual(backstop["reads"], 14993)

    def test_reverse_lookup_and_truncated_ranks(self):
        for scene in ("lookup", "stop_gap"):
            s = self.r[scene]["overall"]["4"]
            self.assertEqual((s["checks"], s["hits"], s["unknown"]), (28, 28, 0))
        self.assertEqual(self.r["lookup"]["overall"]["4"]["reads"], 3261)
        self.assertEqual(self.r["stop_gap"]["overall"]["4"]["reads"], 1271)
        self.assertEqual(self.doc["alternate"]["lookup"]["4"]["reads"], 72)
        data = deepcopy(self.doc["evidence"])
        data["metro"][0]["rows"][0][6:8] = [2, 2]
        with self.assertRaises(ValueError):
            study.report(data)

    def test_reject_modified_aggregates(self):
        d = deepcopy(self.doc)
        d["results"]["ceiling"]["4"] += 1
        with self.assertRaises(ValueError):
            study.verify(d)
        d = deepcopy(self.doc)
        d["evidence"]["metro"][0]["rows"].pop()
        with self.assertRaises(ValueError):
            study.verify(d)
