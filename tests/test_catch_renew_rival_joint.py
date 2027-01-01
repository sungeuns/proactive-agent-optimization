"""Independent suffix witnesses for any local threshold, plus control failures."""

import json
import unittest
from collections import Counter
from hashlib import sha256
from itertools import product

from optional import catch_renew_rival_joint as trial


def evaluate(rows):
    main = Counter(dict.fromkeys(trial.COUNTS, 0))
    trial.evaluate(rows, trial.records(rows), main, main.copy())
    return main


class JointEvidence(unittest.TestCase):
    def test_pinned(self):
        raw = trial.OUT.read_bytes()
        self.assertEqual(sha256(raw).hexdigest(), trial.PIN)
        trial.validate(json.loads(raw))

    def test_all_three_level_sequences(self):
        # Each scalar sequence is realizable as a series of minimum prices.
        for group in product((1, 3, 5), repeat=8):
            points = trial.peaks(group)
            self.assertEqual(
                points,
                [
                    (i, group[i])
                    for i in range(6, -1, -1)
                    if group[i] > max(group[i + 1 :])
                ],
            )
            self.assertEqual(trial.expand(group[-1], trial.changes(group)), group)
            for start in range(7):
                for cap in range(group[-1], 7):
                    latest = max(
                        (j for j in range(start, 7) if group[j] > cap), default=None
                    )
                    self.assertEqual(trial.witness(points, start, cap), latest)

    def test_tie_is_last_and_start_inclusive(self):
        points = trial.peaks((7, 9, 9, 5, 5, 4, 3, 3))
        self.assertEqual(points, [(5, 4), (4, 5), (2, 9)])
        self.assertEqual(trial.witness(points, 2, 5), 2)
        self.assertIsNone(trial.witness(points, 3, 5))
        self.assertIsNone(trial.witness(points, 0, 9))
        self.assertEqual(trial.peaks((4, 4, 4, 4, 4, 4, 4, 4)), [])

    def test_peaks_at_different_times(self):
        rows = [(8, 10), (12, 8), (9, 11)] + [(8, 8)] * 5
        x = evaluate(rows)
        self.assertEqual(x["unsafeFalse"], 1)
        self.assertEqual(x["joint"], 0)
        self.assertEqual(x["pastSame"], 0)

    def test_disjoint_summaries_hide_true_overlap(self):
        rows = [(9, 10), (12, 12), (13, 8), (7, 14)] + [(8, 8)] * 4
        x = evaluate(rows)
        self.assertEqual(
            (x["same"], x["pastSame"], x["joint"], x["lastTie"]), (0, 0, 1, 1)
        )
        self.assertEqual(trial.records(rows)["groupPeaks"][0], [(1, 12)])

    def test_current_high_price_discards_prior_witness(self):
        rows = [(9, 10), (12, 12)] + [(8, 8)] * 5 + [(7, 13)]
        x = evaluate(rows)
        self.assertEqual((x["same"], x["pastSame"], x["true"]), (0, 1, 1))

    def test_serialization_and_corruption(self):
        rows = [(9, 10), (12, 12), (13, 8), (7, 14)] + [(8, 8)] * 4
        tables = trial.records(rows)
        trial.audit(rows, tables)
        for kind, summary in tables.items():
            args = (kind, 500, 12, (8, 8), summary)
            blob = trial.encode(*args)
            self.assertEqual(trial.decode(blob), args)
            self.assertEqual(len(blob), 24 + len(summary) + 5 * sum(map(len, summary)))
            for invalid in (b"", b"K" + blob[1:], blob[:-1], blob + b"x"):
                with self.assertRaises(ValueError):
                    trial.decode(invalid)
        for points in [[(1, 7)], [(1, 9), (0, 9)], [(1, 9), (2, 10)], [(7, 123)]]:
            blob = trial.encode("groupPeaks", 500, 12, (8, 8), [points])
            with self.assertRaises(ValueError):
                trial.decode(blob)

    def test_matrix_consistency(self):
        for path in (
            ("main", "joint"),
            ("sweep", "true"),
            ("main", "unsafeFalse"),
            ("wire", "groupChanges", "plain"),
            ("wire", "pastPeaks", "rows"),
        ):
            payload = json.loads(trial.OUT.read_bytes())
            obj = payload
            for k in path[:-1]:
                obj = obj[k]
            obj[path[-1]] += 1
            with self.assertRaises(ValueError):
                trial.validate(payload)


if __name__ == "__main__":
    unittest.main()
