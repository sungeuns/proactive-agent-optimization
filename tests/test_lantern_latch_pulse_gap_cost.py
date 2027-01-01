"""Scope, information loss and reconstruction for the synthetic gap benchmark."""

import unittest
from itertools import product
from unittest.mock import patch

from optional import lantern_latch_pulse_gap_cost as cost


class GapCostTest(unittest.TestCase):
    def test_same_maximum_and_final_can_hide_different_origins(self):
        early = [(99000, 102000, 99000, 99000)]
        late = [(99000, 99000, 102000, 99000)]
        self.assertEqual(cost.integers("maxima", early), cost.integers("maxima", late))
        for history, when in ((early, 3), (late, 4)):
            for arm in cost.TAGS:
                raw, _ = cost.integers(arm, history)
                found = cost.recover(arm, raw, history)
                self.assertEqual(found, {0: None if arm == "maxima" else when})
        # Repeated exact-limit prices and ended reentries must not create extra work.
        ended = [(100001, 100000, 100001, 100000, 100001)]
        self.assertEqual(cost.scan(ended), (2, {}))
        for arm in cost.TAGS:
            raw, _ = cost.integers(arm, ended)
            self.assertFalse(cost.recover(arm, raw, ended))

    def test_controls_decode_equal_prices_reentries_and_all_declines(self):
        for n in range(2, 6):
            columns = list(product((99999, 100000, 100001), repeat=n))
            _, active = cost.scan(columns)
            for arm in cost.TAGS:
                raw, _ = cost.integers(arm, columns)
                matched = cost.recover(arm, raw, columns)
                self.assertEqual(
                    matched, dict.fromkeys(active) if arm == "maxima" else active
                )
                for broken in (raw[:-1], raw + b"\0", b"X" + raw[1:]):
                    with self.assertRaises(ValueError):
                        cost.recover(arm, broken, columns)

    def test_compose_and_review_actual_sheets(self):
        row = cost.measure_row(1, 257, "toggle")
        self.assertEqual((row["parts"], row["episodes"], row["ended"]), (8, 128, 127))
        self.assertEqual((row["endpoint"], row["active"], row["recovered"]), (0, 1, 1))
        self.assertEqual(
            row,
            next(
                r
                for r in cost.read()["rows"]
                if r["size"] == 1 and r["sheets"] == 257 and r["pattern"] == "toggle"
            ),
        )
        with (
            patch.object(cost.g, "merge", return_value=b"invalid"),
            self.assertRaises(ValueError),
        ):
            cost.measure_row(1, 257, "flat")

    def test_pinned_counts_and_known_adverse_cases(self):
        rows = cost.read()["rows"]
        self.assertEqual(len(rows), 24)
        self.assertEqual(
            [
                sum(r[k] for r in rows)
                for k in ("episodes", "ended", "active", "endpoint", "recovered")
            ],
            [4420, 4359, 61, 44, 61],
        )
        for row in rows:
            arms = row["arms"]
            if row["sheets"] == 2:
                self.assertLess(arms["csv"]["body"], arms["json"]["body"])
            if row["pattern"] == "fall" and row["sheets"] == 4097 and row["size"] == 10:
                self.assertEqual(
                    [arms[k]["max_values"] for k in cost.ARMS], [4097, 4096, 4097, 2, 2]
                )
                self.assertEqual(
                    [arms[k]["body"] for k in cost.ARMS], [97139, 163, 178, 41, 425]
                )
            self.assertLess(
                min(arms[k]["body"] for k in cost.TAGS), arms["json"]["body"]
            )

    def test_saved_verification_checks_losses_size_and_limits(self):
        for key in ("active", "ended", "recovered", "endpoint", "parts"):
            doc = cost.read()
            doc["rows"][-1][key] += 1
            with self.assertRaises(ValueError):
                cost.check(doc)
        for key in ("max_values", "body"):
            doc = cost.read()
            doc["rows"][-1]["arms"]["peaks"][key] -= 1
            with self.assertRaises(ValueError):
                cost.check(doc)
