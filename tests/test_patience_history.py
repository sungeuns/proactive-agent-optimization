"""No network or source files. Small counterexamples for the historical tie-breaker."""

import json
import unittest

from optional import patience_history as h


def row(mask, vote=0, seen=0x3FFF):
    return h.Record(seen, mask, 0, vote, vote, 0)


class PatienceHistory(unittest.TestCase):
    def test_integral_cents(self):
        self.assertEqual(
            [h.cents(v) for v in ("1", "1.2", "0.01", "0.29")], [100, 120, 1, 29]
        )
        for text in ("0", "0.001", "-1", "1.", "1e3"):
            with self.assertRaises(ValueError):
                h.cents(text)

    def test_calendar_triples_exclude_registration_and_gaps(self):
        key = (9, 1)
        stream = iter(
            [
                {key: v} if v else {}
                for v in (9, 8, 9, 8, 0, 10, 9, 9, 0, 7, 7, 7, 7, 6, 8)
            ]
        )
        groups, info = h.history(stream)
        self.assertEqual(
            (info["drops"], info["rebounds"], info["missing_next"]), (2, 1, 1)
        )
        self.assertEqual(next(stream), {key: 8})
        for subset, k in zip(groups, (key, 9, 1), strict=True):
            self.assertEqual(subset[k], [1, 2])

    def test_unknown_falls_between_symmetric_positive_and_negative(self):
        data = [{(1, 1): [1, 1], (1, 2): [0, 1]}, {}, {}]
        scores = h.ranks([(1, 1), (1, 2), (1, 3)], data, {"rebounds": 1, "drops": 2})
        self.assertEqual(scores, ([2, 0, 1], [0, 0, 0], [1, 1, 0]))

    def test_prior_gap_and_right_censoring(self):
        cases = [
            (row(2, seen=6), (0, 0, 2)),
            (row(3), (3, 0, 0)),
            (row(1, seen=5), (0, 0, 0)),
            (row(1 << 13), (0, 0, 0)),
            (row(1), (1, 1, 1)),
            (row(0), (0, 0, 0)),
        ]
        for record, expected in cases:
            event = h.classify(record)
            self.assertEqual(
                tuple(event[k] for k in ("within", "one", "next")), expected
            )

    def test_rank_only_first_appearances_then_original_order(self):
        rows = [row(7, 1), row(15, 2), row(1, 4), row(2, 0)]
        hits, stats = h.trial(rows, [0, 1, 2, 3], "pair", 1)
        self.assertEqual(hits, [4, 8, 1, 2])
        self.assertEqual(stats, {"checks": 4, "missing": 0})

    def test_cumulative_memory_retains_gap_and_ties(self):
        rows = [row(5, 2, 5), row(1, 2), row(4, 0)]
        for mode in ("pair", "unseen", "marginal"):
            self.assertEqual(h.trial(rows, [1, 0, 2], mode, 1)[0], [0, 1, 4])

    def test_round_spends_budget_on_missing(self):
        hits, stats = h.trial([row(2, seen=2), row(2)], [0, 1], "round", 1)
        self.assertEqual(hits, [0, 2])
        self.assertEqual(stats, {"checks": 14, "missing": 13})

    def test_pinned_evidence_and_no_user_fields(self):
        data = json.loads(h.OUT.read_text())["panels"]
        data["2026-06"]["counts"][0] = 1
        with self.assertRaises(ValueError):
            h.build(data)
        with self.assertRaises(ValueError):
            h.unpack(dict(data["2025-10"], price=5))
