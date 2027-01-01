"""Exhaustively verify eligibility windows and both historical representations."""

import unittest
from itertools import product

from optional import lantern_peak_panel as peak


def days(values):
    return [(x, 0, False, False) for x in values]


def evidence(values, last=0):
    _, states = peak.histories(days(values))
    return dict(zip(peak.METHODS, peak.witnesses(states[-1], last), strict=True))


class PeakPanelTests(unittest.TestCase):
    def test_exhaustive_replay(self):
        # Each prefix is a possible return. Every earlier date may be the last visit.
        for totals in product(range(1, 4), repeat=6):
            _, states = peak.histories(days(totals))
            for i in range(1, len(totals)):
                current = states[i]
                for left in range(i):
                    segment = totals[left + 1 : i + 1]
                    proof = dict(
                        zip(peak.METHODS, peak.witnesses(current, left), strict=True)
                    )
                    self.assertEqual(proof["suffix"], max(segment))
                    for cap in range(4):
                        latest = max(
                            (j for j in range(left + 1, i + 1) if totals[j] > cap),
                            default=None,
                        )
                        self.assertEqual(
                            peak.over_date(current.peaks, left, cap), latest
                        )
                        if max(totals[left], totals[i]) <= cap:
                            need = any(x > cap for x in segment)
                            for mode in ("suffix", "turn8", "unlimited_turns"):
                                self.assertEqual(proof[mode] > cap, need)

    def test_latest_tied_peak_and_obsolete_max(self):
        values = [10, 8, 9, 9, 7]
        _, states = peak.histories(days(values))
        self.assertEqual(states[-1].peaks, ((0, 10), (3, 9), (4, 7)))
        self.assertEqual(peak.over_date(states[-1].peaks, 1, 8), 3)
        self.assertEqual(peak.over_date(states[-1].peaks, 3, 8), None)
        self.assertEqual(evidence(values, 1)["old_max"], 0)

    def test_two_previous_runs_can_miss(self):
        witnesses = evidence([90, 110, 99, 97, 90])
        self.assertEqual(witnesses["total2"], 99)
        self.assertEqual(witnesses["turn1"], 110)
        self.assertEqual(witnesses["suffix"], 110)

    def test_equal_total_varying_components(self):
        values = [(n, m, False, False) for n, m in [(8, 2), (11, 0), (9, 1), (8, 2)]]
        _, states = peak.histories(values)
        proof = dict(zip(peak.METHODS, peak.witnesses(states[-1], 0), strict=True))
        self.assertEqual(proof["total1"], 11)
        self.assertEqual(proof["pair1"], 10)

    def test_earlier_expired_window_is_not_recoverable(self):
        values = [100, 85, 100, 85, 85, 100, 89]
        labels, counts = peak.windows(values, 90)
        self.assertEqual(counts[-1], 3)
        self.assertEqual(labels[-1], 6)
        period = peak.Period((6,))
        period.record("code", "seller", days(values), 100)
        actual = peak.rates(period.dump()["schedules"]["6"]["budgets"]["10"], 1, 6, 6)
        self.assertEqual(actual["open_at_visit"], 1)
        self.assertEqual(actual["expired"], 2)

    def test_bounded_turns_can_be_exhausted(self):
        # Nine decreasing peaks and equal troughs. The oldest is the only exit.
        values = [1] + [x for height in range(11, 2, -1) for x in (height, 1)]
        proof = evidence(values)
        self.assertEqual(proof["turn8"], 10)
        self.assertEqual(proof["unlimited_turns"], 11)
        self.assertEqual(proof["suffix"], 11)
        # A later rebound can prune newer peaks but cannot recover an evicted one.
        proof = evidence(values + [10, 1])
        self.assertEqual(proof["turn8"], 10)
        self.assertEqual(proof["unlimited_turns"], 11)

    def test_quality_and_censoring(self):
        seq = {0: (10, 5, True, False), 2: (10, 5, False, False)}
        self.assertEqual(peak.quality(seq, 0, 2, seq[0], {0, 2}, 2), "inside_calendar")
        self.assertEqual(peak.quality(seq, 0, 2, seq[0], {0, 1, 2}, 2), "inside_offer")
        seq[1] = seq[0]
        self.assertEqual(
            peak.quality(seq, 0, 2, seq[0], set(seq), 2), "different_flags"
        )
        self.assertEqual(peak.quality(seq, 0, 3, seq[0], set(seq), 2), "censored")

    def test_offline_and_independent_check(self):
        doc = peak.verify()
        for run, expected in [("1", (857, 731, 33)), ("2", (563, 412, 21))]:
            main = doc["results"][run]["21"]["schedules"]["7"]["5"]
            self.assertEqual(
                tuple(main[k] for k in ("started", "open_at_visit", "merged")), expected
            )
            self.assertEqual(main["missed_by_history"]["total2"], 2)
            self.assertEqual(main["missed_by_history"]["turn8"], 0)
            self.assertEqual(main["missed_by_history"]["suffix"], 0)
        doc["source"]["panels"]["2"]["direct"]["merged"] += 1
        with self.assertRaises(ValueError):
            peak.package(doc["source"])
