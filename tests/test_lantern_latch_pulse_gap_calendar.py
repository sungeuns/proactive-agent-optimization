"""Causal public history and independent appointment checks without raw data."""

import unittest
from collections import deque
from itertools import product

from optional import lantern_latch_pulse_gap_calendar as m


def direct(marked, fixed):
    """Independently remove covered cells and construct whole remaining packets."""
    planned = sorted([(i + 1) * 10800 for i in fixed] + [m.WEEK])
    left = [
        (s, hit) for s, hit in marked if not any(p - 10800 < s <= p for p in planned)
    ]
    visits = []
    frames = sent = 0
    while left:
        start = left[0][0]
        next_read = next(t for t in planned if t >= start)
        if next_read <= start + 10800:
            left = left[1:]
            continue
        body = [v for v in left if v[0] <= start + 10200]
        left = left[len(body) :]
        frames += len(body)
        sent += 1
        if any(hit for _, hit in body):
            visits.append(start + 10800)
    room = 56 - len(fixed)
    return sorted(planned + visits[:room]), sent, frames, max(0, len(visits) - room)


class Calendar(unittest.TestCase):
    def test_counts_days_not_rows_at_exact_local_boundaries(self):
        self.assertEqual(
            m.slots(
                [(1, True), (2, True), (10800, False), (10801, False), (m.WEEK, True)]
            ),
            {0, 1, 55},
        )
        weeks = [{0, 8, 16, 24, 32}] * 3 + [{0, 8}]
        p = m.calendars(weeks)
        self.assertEqual(p["weekday4"], {0, 8})
        self.assertEqual(p["weekday3"], {0, 8, 16, 24, 32})
        self.assertEqual(p["pooled60"], set(range(0, 56, 8)))
        self.assertEqual(p["pooled75"], set())
        with self.assertRaises(ValueError):
            m.calendars(weeks[:3])

    def test_no_lookahead_and_suppressed_events_remain_in_public_ledger(self):
        history = deque(maxlen=4)

        def week(changes):
            return m.week(changes, [(98, 102)], [100], history)

        for data in [[], [(1, 0, 110, 100)], [(1, 0, 105, 102)], [(1, 0, 105, 102)]]:
            self.assertIsNone(week(data))
        # The fourth activity does not affect this week's plan.
        c, arms = week([(1, 0, 105, 102)])
        self.assertEqual((c["episodes"], c["public_frames"]), (0, 1))
        self.assertEqual(arms["weekday4"]["fixed"], 0)
        self.assertEqual(
            (arms["weekday3"]["fixed"], arms["weekday3"]["suppressed"]), (1, 1)
        )
        self.assertEqual(arms["weekday3"]["empty_private"], 1)
        _, future = week([])
        self.assertEqual(
            (future["weekday4"]["fixed"], future["weekday4"]["requests"]), (1, 2)
        )
        self.assertEqual(future["weekday4"]["empty_public"], 1)

    def test_pending_timer_survives_later_check_and_exact_tie_is_silent(self):
        self.assertEqual(
            m.schedule([(999, True), (10801, True)], {1}),
            ([11799, 21600, m.WEEK], 1, 1, 0),
        )
        self.assertEqual(
            m.schedule([(10800, True), (21600, True)], {1}), ([21600, m.WEEK], 0, 0, 0)
        )
        self.assertEqual(
            m.schedule([(m.WEEK - 10800, True), (m.WEEK, True)], set()),
            ([m.WEEK], 0, 0, 0),
        )
        self.assertEqual(
            m.schedule([(m.WEEK - 10801, True)], set()), ([m.WEEK - 1, m.WEEK], 1, 1, 0)
        )

    def test_exhaustive_packet_and_fixed_slot_interleavings(self):
        times = [1, 600, 10201, 10800, 10801, 21600, 21601]
        for state in product((-1, 0, 1), repeat=len(times)):
            marked = [(t, bool(v)) for t, v in zip(times, state, strict=True) if v >= 0]
            for fixed in (set(), {0}, {1}, {2}, {0, 2}, {0, 1, 2}):
                self.assertEqual(m.schedule(marked, fixed), direct(marked, fixed))
        # At most 56 pre-close reads, keeping room for the later appointments.
        dense = [(t, True) for t in range(1, m.WEEK, 10201)]
        for fixed in (set(), {53, 54}, set(range(55))):
            self.assertEqual(m.schedule(dense, fixed), direct(dense, fixed))
            self.assertLessEqual(len(m.schedule(dense, fixed)[0]), 57)

    def test_no_free_first_week_oracle_and_previous_controls_match(self):
        d = m.read()
        old = m.band.read()
        for years in (m.MAIN, m.EXTRA):
            for size in m.SIZES:
                now = m.totals(d, size, years)
                prev = m.band.totals(old, size, "all", years)
                for name in ("hourly", "three", "band_long"):
                    for field in m.core.FIELDS:
                        self.assertEqual(
                            now["arms"][name][field], prev["arms"][name][field]
                        )
                for cohort in m.COHORTS:
                    result = m.totals(d, size, years, cohort)
                    for name in m.RULES:
                        row = result["arms"][name]
                        self.assertEqual(row["mask_bytes"], result["weeks"] * 7)
                        self.assertEqual(
                            row["operations"], row["requests"] + row["sent"]
                        )
                        self.assertGreaterEqual(
                            row["requests"], row["fixed"] + result["weeks"]
                        )
        d["panels"]["2018"]["500"]["low"]["arms"][m.PRIMARY]["fixed"] += 10**7
        with self.assertRaises(ValueError):
            m.check(d)
