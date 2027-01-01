"""Exact target checks, optimal one-shot ceilings and historical policy aggregates."""

import hashlib
import json
import unittest
from collections import Counter
from itertools import product

from optional import mail_history as h


class MailHistory(unittest.TestCase):
    def test_amount_threshold_by_enumeration(self):
        for rule, mode in product(("before", "after", "credit", "free"), h.MODES):
            threshold = {"free": 0, "credit": 800}.get(rule, 1000)

            def quote(p, threshold=threshold, rule=rule, mode=mode):
                net = (9 * p + 9) // 10
                paid = net + (
                    0 if (p if rule == "before" else net) >= threshold else 200
                )
                return (
                    paid if mode == "required" else min(paid, p + 200 * (p < threshold))
                )

            amounts = [quote(p) for p in range(1, 1500)]
            self.assertEqual(amounts, [h.total(p, rule, mode) for p in range(1, 1500)])
            for ceiling in (0, 1, 199, 200, 799, 800, 900, 999, 1000, 1010, 1200):
                feasible = 0
                for p, total in enumerate(amounts, 1):
                    if p % 37 == 0 or p in (
                        1,
                        2,
                        800,
                        801,
                        999,
                        1000,
                        1001,
                        1111,
                        1112,
                    ):
                        self.assertEqual(h.target(p, ceiling, rule, mode), feasible)
                    if total <= ceiling:
                        feasible = p

    def test_upper_bound_over_every_product_target(self):
        # Explicitly try every positive cent below the registration price.
        for prefix in (1000, 1200):
            for points in product((0, 890, 1000, 1100, 1120, 1200), repeat=3):
                line = (prefix,) + (0,) * 7 + points
                hits = set()
                for target in range(1, prefix):
                    for day, p in enumerate(points, 22):
                        if 0 < p <= target:
                            hits.add(day)
                            break
                for case, mode in product(h.CASES, h.MODES):
                    eligible, oracle, _, wins = h.walk(line, case, mode)
                    self.assertEqual(set(oracle), hits.intersection(eligible))
                    for name in (*h.SINGLE, "rearm"):
                        if name in wins:
                            self.assertIn(wins[name], oracle)

    def test_early_false_signal_and_recovery_above_old_low(self):
        eligible, bound, checks, wins = h.walk(
            (1200, 1100, 1120, 900), "fixed", "required"
        )
        self.assertEqual((eligible, bound), ([16, 17], [17]))
        self.assertEqual(checks["target"], [15])
        self.assertNotIn("target", wins)
        self.assertEqual(checks["rearm"], [15, 17])
        self.assertEqual(wins["rearm"], 17)
        self.assertEqual(wins["changes"], 16)
        self.assertEqual(checks["daily"], [15, 16])

    def test_delay_consumes_brief_window(self):
        line = (1000,) * 10 + (0, 1000)
        eligible, oracle, _, wins = h.walk(line, "brief", "required")
        self.assertEqual(eligible, [23])
        self.assertFalse(oracle)
        self.assertNotIn("delayed", wins)
        self.assertEqual(wins["regional"], 23)
        self.assertNotIn("changes", wins)
        self.assertEqual(wins["reset"], 23)

    def test_reset_after_stale_one_shot(self):
        line = (1200,) + (1100,) * 8 + (1150, 1120)
        good, _, checks, wins = h.walk(line, "switch", "required")
        self.assertEqual(good, [24])
        self.assertEqual(checks["once_terms"], [15, 23])
        self.assertEqual(wins["reset"], 24)
        self.assertNotIn("once_terms", wins)
        self.assertNotIn("rearm", wins)

    def test_local_cart_is_not_public(self):
        line = (900,) * 13
        _, _, _, wins = h.walk(line, "cart", "required")
        self.assertNotIn("regional", wins)
        self.assertEqual(wins["both"], 23)
        self.assertEqual(wins["delayed"], 24)
        self.assertEqual(
            h.walk((900,) * 9 + (0, 0, 900), "cart", "required")[-1]["both"], 25
        )

    def test_decisions_are_prefix_invariant(self):
        line = (1200, 1100, 1100, 0, 0, 1150, 1100, 1150, 1100, 1150, 1120, 750)
        for case, mode in product(h.CASES, h.MODES):
            data = h.walk(line, case, mode)
            for k in range(1, len(line) + 1):
                *_, checks, wins = h.walk(line[:k], case, mode)
                for method, events in data[2].items():
                    self.assertEqual(checks[method], [d for d in events if d < 14 + k])
                self.assertEqual(
                    wins, {name: d for name, d in data[3].items() if d < 14 + k}
                )

    def test_no_evidence_no_check(self):
        row = h.score(
            Counter({(1000, 0, 0, 0): 10, (1100, 1100, 1100, 1100): 4}),
            "fixed",
            "required",
        )
        self.assertEqual(row["eligible"], 0)
        self.assertEqual(row["results"]["daily"]["no_opportunity_checks"], 12)

    def test_months(self):
        raw = h.RESULT.read_bytes()
        self.assertEqual(
            hashlib.sha256(raw).hexdigest(),
            "c9365d04768d1b65bd3d611217184c9a29b85fa41e800a7588e1af22770c19d1",
        )
        d = json.loads(raw)
        h.verify(d)
        self.assertEqual(
            [d[m]["source_rows"] for m in h.MONTHS], [1912731, 2323499, 1815849]
        )
        d["2026-07"]["cases"]["required-cart"]["first_bound"] = 0
        with self.assertRaises(ValueError):
            h.verify(d)
