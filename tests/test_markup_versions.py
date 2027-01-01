"""Equality-only decisions, delayed labels and registration costs."""

import json
import unittest
from itertools import product

from optional import markup_versions as lab


class VersionTest(unittest.TestCase):
    def test_changed_fee_without_a_unit_change(self):
        same = lab.prices([(100, 20), (100, 20), (100, 5)])
        r = lab.measure(same, 110)
        self.assertEqual(r["unit_cache"]["hits"], 0)
        self.assertEqual(r["retry"]["checks"], 2)
        self.assertEqual(
            r["version"], {"checks": 1, "eligible": 1, "hits": 1, "first_hit": 1}
        )
        self.assertEqual(r["version_lag"]["checks"], 0)
        self.assertEqual(r["version_lag"]["hits"], 0)
        self.assertEqual(r["churn"], r["retry"])

    def test_version_change_after_a_failed_check_and_delayed_posting(self):
        old = lab.prices([(100, 20), (99, 25), (99, 24)])
        current = lab.measure(old, 110)
        self.assertEqual(current["version"]["checks"], 2)
        old[2]["shipping"] = 25
        self.assertEqual(lab.measure(old, 110)["version"]["checks"], 1)
        old[2]["total"] = 109
        out = lab.measure(old, 110)
        self.assertEqual(out["version"]["hits"], 0)
        self.assertEqual(out["version_retry"]["hits"], 1)
        # A delayed version happens to force a single later check here.
        self.assertEqual(out["version_lag"]["hits"], 1)
        self.assertEqual(out["version_lag"]["checks"], 1)

    def test_equality_is_the_only_information_in_the_label(self):
        a = lab.prices([(90, 50), (80, 30), (80, 10)])
        b = [dict(row, shipping=label) for row, label in zip(a, (0, 1, 2), strict=True)]
        for name in ("version_once", "version_retry", "version", "version_lag"):
            self.assertEqual(lab.tool.score(a, name, 100), lab.tool.score(b, name, 100))
        self.assertEqual(lab.measure(a, 100)["version_once"]["hits"], 0)
        self.assertEqual(lab.measure(a, 100)["version"]["hits"], 1)

    def test_exhaustive_small_histories_match_direct_evaluation(self):
        prices = list(product(range(1, 5), range(3)))
        grouped = lab.GroupedPrices()
        all_rows = []
        seen = {}
        for rows in product(prices, repeat=3):
            grouped.add(rows)
            cap = sum(rows[0]) * 95 // 100
            key = lab.group_key(rows, cap)
            r = lab.measure(lab.prices(rows), cap)
            self.assertEqual(seen.setdefault(key, r), r)
            for method in ("version", "version_retry"):
                self.assertEqual(r[method]["first_hit"], r["retry"]["hits"])
                self.assertLessEqual(r[method]["checks"], r["retry"]["checks"])
            self.assertEqual(r["churn"], r["retry"])
            all_rows.append((1, r))
        self.assertEqual(grouped.summary(), lab.combine(all_rows))

    def test_totals_match_independent_counts(self):
        files = (lab.OUT, lab.PAID_OUT)
        self.assertEqual(tuple(map(lab.digest, files)), lab.PINS)
        a, b = [json.loads(f.read_bytes()) for f in files]
        lab.audit(a, b)
        outcomes = [a["panels"][k] for k in ("1", "2", "woo")] + [b["state"]]
        for group, (baseline, checks, hits) in zip(
            outcomes,
            [
                (867186, 18287, 13113),
                (70371, 2284, 1817),
                (36, 32, 18),
                (9893, 5676, 1149),
            ],
            strict=True,
        ):
            rules = group["policies"]
            self.assertEqual(rules["retry"]["checks"], baseline)
            self.assertEqual(rules["version"]["checks"], checks)
            self.assertEqual(rules["version"]["first_hit"], hits)
            self.assertLess(rules["version_lag"]["first_hit"], hits)
            self.assertLess(
                (baseline + group["watches"]) / (checks + group["watches"]), 3
            )
        b["state"]["policies"]["version"]["hits"] -= 1
        with self.assertRaises(ValueError):
            lab.audit(a, b)
