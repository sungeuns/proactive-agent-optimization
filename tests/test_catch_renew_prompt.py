"""Budget fairness, stale arrivals, independent cadence checks and gap handling."""

import itertools
import json
import unittest
from unittest.mock import patch

from optional import catch_renew_prompt as study


def simulate(values, slots=None):
    slots = slots or len(values)
    signals = []
    active = {}
    for i, v in enumerate(values):
        active, fired = study.emit(active, {101: v}, i)
        if 101 in fired:
            signals.append(i)
    schedule = study.arrivals([(i + 1) * 3600000 for i in range(slots)])
    return study.summarize([(0, values, signals)], len(signals), schedule)


class Scheduled(unittest.TestCase):
    def test_reset_gap_consumption_and_distinct_signals(self):
        state = {}
        events = []
        for i, values in enumerate(
            ([-3, -1], [1, 2], [1, 2], [2, 1], [-2, -5], [0], [1, 1])
        ):
            state, fired = study.emit(state, dict(enumerate(values)), i)
            events.append(fired)
        self.assertEqual(events, [{}, {0: 0}, {}, {}, {}, {}, {}])
        for i, v in enumerate((-3, 1, -4, 1), 7):
            state, fired = study.emit(state, {1: v}, i)
        self.assertEqual(fired, {1: 9})

    def test_phase_budgets_and_late_signal_cannot_claim_a_different_offer(self):
        # Five future slots imply five one-check and nine zero-check offsets.
        result = simulate([1, -2, 1, -3, 1, -4])["cases"]["14"]
        self.assertEqual(result["base"]["allocated"], 5)
        early = result["delays"]["p0"]
        self.assertEqual((early["checks"], early["hit"], early["budget"]), (5, 5, 23))
        late = result["delays"]["p2"]
        self.assertEqual((late["hit"], late["stale"], late["panel"]), (0, 5, 14))

    def test_gap_does_not_shrink_planned_budget(self):
        case = simulate([1, -3, 1, 0], slots=15)["cases"]["14"]
        self.assertEqual(
            (case["base"]["allocated"], case["base"]["periodic_checks"]), (14, 2)
        )
        self.assertEqual(case["delays"]["p0"]["partial_hit"], 14)
        self.assertEqual(case["delays"]["p1"]["partial_gap"], 14)

    def test_arrive_at_first_observation_after_wall_clock_delay(self):
        observed = study.arrivals([i * 3600000 for i in (1, 4, 7, 8, 16)])
        self.assertEqual(observed["h6"], [2, 4, 4, 4, 5])
        self.assertEqual(observed["h12"], [4, 4, 5, 5, 5])
        with self.assertRaises(ValueError):
            study.arrivals([2, 1])

    def test_phase_mask_matches_literal_count(self):
        for first, length, step in itertools.product(
            range(1, 20), range(25), study.STEPS
        ):
            seen = study.mask(first, first + length, step)
            actual = {p for p in range(step) if seen & (1 << p)}
            self.assertEqual(
                actual, {(t - 1) % step for t in range(first, first + length)}
            )

    def test_simulated_budgets_against_one_offset_at_a_time(self):
        # Build fully closed runs from every eight-point pattern of regular and sale.
        for sequence in itertools.product((1, -2), repeat=8):
            values = (1, *sequence, -2)
            case = simulate(values)["cases"]["7"]
            starts = [
                i for i in range(1, len(values)) if values[i - 1] < 0 and values[i] > 0
            ]
            runs = [set(range(i, values.index(-2, i))) for i in starts]
            for delay in study.PLATES:
                result = case["delays"][f"p{delay}"]
                hits = checks = lost = gained = 0
                for first in range(1, 8):
                    visits = set(range(first, len(values), 7))
                    periodic = {i for i, run in enumerate(runs) if run & visits}
                    events = set()
                    budget = len(visits)
                    for i, start in enumerate(starts):
                        if not budget or start + delay >= len(values):
                            break
                        budget -= 1
                        checks += 1
                        if start + delay in runs[i]:
                            events.add(i)
                    hits += len(events)
                    lost += len(periodic - events)
                    gained += len(events - periodic)
                self.assertEqual(
                    (hits, checks, lost, gained),
                    tuple(result[k] for k in ("hit", "checks", "lost", "gained")),
                )

    def test_corrupt_anonymous_rollups_are_rejected(self):
        for edit in (
            lambda c: c["base"].update(allocated=False),
            lambda c: c["base"].update(no_visit=10**9),
            lambda c: c["delays"]["p0"].update(stale=1),
            lambda c: c["delays"]["p4"].update(gained=-1),
            lambda c: c["delays"]["h12"].update(duplicates=1),
            lambda c: c["delays"]["h72"].update(unknown=[]),
        ):
            doc = json.loads(study.FILE.read_bytes())
            edit(doc["panels"]["summer"]["regions"]["us"]["cases"]["14"])
            with self.assertRaises(ValueError):
                study.report(doc)

    def test_catalogue_signals_include_unwatched_and_preregistration_entries(self):
        records = ({8: -2, 16: -3}, {8: 3, 16: 1}, {8: 1}, {8: -4}, {8: 2}, {8: -3})
        files = [{"end": i + 1} for i in range(len(records))]

        def rows(file, audit, folder):
            return records[file["end"] - 1]

        with (
            patch.object(study.cal, "metadata", return_value=files),
            patch.object(study.cal, "stamp", side_effect=lambda value: value),
            patch.object(study.cal, "read", side_effect=rows),
        ):
            paths, _, totals, _ = study.load(study.cal)
        self.assertEqual(sum(totals), 3)
        self.assertEqual(paths[8], (1, [3, 1, -4, 2, -3], [3]))
        self.assertEqual(paths[16], (1, [1, 0], []))
