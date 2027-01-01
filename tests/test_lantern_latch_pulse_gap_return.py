"""Independent deterministic controls for public follow-up commitments."""

import unittest
from itertools import product

from optional import lantern_latch_pulse_gap_return as m


def direct(marked, repeats, minimum):
    """Consume whole packets then mask only through their last public promise."""
    pending = list(marked)
    visits = []
    sent = frames = 0
    while pending:
        cut = min(pending[0][0] + 10200, m.WEEK)
        body = [x for x in pending if x[0] <= cut]
        frames += len(body)
        sent += 1
        if any(flag for _, flag in body) and cut + 600 < m.WEEK:
            visits.append(cut + 600)
        stop = cut
        if len(body) >= minimum:
            for i in range(1, repeats + 1):
                stop = cut + 600 + i * 10800
                if stop < m.WEEK:
                    visits.append(stop)
        pending = [x for x in pending if x[0] > stop]
    return visits + [m.WEEK], sent, frames


class ReturnTest(unittest.TestCase):
    def test_inclusive_timer_and_silence_do_not_extend_with_new_rows(self):
        ticks = [1, 10201, 10202, 10801, 21601, 21602]
        self.assertEqual(
            list(m.routes(ticks, 1, 2)), [(10201, 0, 2, 1), (31802, 5, 6, 0)]
        )
        # No private crossing anywhere. Commitments must still cost a check.
        visits, cost, risk = m.schedule([(x, False) for x in ticks], 1, 2)
        self.assertEqual(visits, [21601, m.WEEK])
        self.assertEqual((cost["sent"], cost["frames"], cost["suppressed"]), (2, 3, 3))
        self.assertEqual((cost["commits"], cost["no_cross_commits"]), (1, 1))
        self.assertFalse(risk)

    def test_first_ten_minutes_and_exactly_three_hour_boundary(self):
        marked = [(1, False), (2, False), (10202, True), (10202, True), (10801, True)]
        spans = [(10202, 21602), (10202, 21601), (10801, 21602)]
        row = m.grade(spans, {"hourly": set(), "three": set()}, marked, 1, 2)
        self.assertEqual((row["within3h"], row["late"], row["missed"]), (1, 1, 1))
        self.assertEqual((row["risk"], row["risk_late"], row["risk_missed"]), (2, 1, 1))
        self.assertEqual((row["requests"], row["sent"], row["operations"]), (2, 1, 3))
        # Same public packets, now with a qualifying but expired indication.
        marked[0] = (1, True)
        visits, cost, risk = m.schedule(marked, 1, 2)
        self.assertEqual(visits, [10801, 21601, m.WEEK])
        self.assertFalse(risk)
        self.assertEqual(cost["no_cross_commits"], 0)

    def test_close_deduplicates_promises_and_charges_last_unread_packet(self):
        for t in (m.WEEK - 21600, m.WEEK - 21599, m.WEEK - 2):
            marked = [(t, True), (t + 1, True), (m.WEEK, True)]
            visits, cost, _ = m.schedule(marked, 3, 2)
            self.assertEqual(visits.count(m.WEEK), 1)
            self.assertEqual(cost["commits"], 0)
            self.assertEqual(cost["sent"], 1)
            self.assertEqual(visits[-1], m.WEEK)
        self.assertEqual(m.schedule([], 2, 1)[0], [m.WEEK])

    def test_every_boundary_subset_matches_independent_packet_removal(self):
        times = (1, 10201, 10202, 21601, 21602, 32401, 32402, m.WEEK)
        for markers in product((-1, 0, 1), repeat=len(times)):
            marked = [
                (t, bool(v)) for t, v in zip(times, markers, strict=True) if v >= 0
            ]
            for repeat, n in ((0, 1), (1, 1), (1, 2), (2, 2), (3, 4), (3, 8)):
                visits, cost, _ = m.schedule(marked, repeat, n)
                self.assertEqual(
                    (visits, cost["sent"], cost["frames"]), direct(marked, repeat, n)
                )
                self.assertEqual(cost["suppressed"] + cost["frames"], len(marked))

    def test_weekly_cohort_is_selected_before_silence(self):
        parts = {k: m.blank() for k in m.COHORTS["all"]}
        for edits in (
            [],
            [(1, 0, 130, 129)],
            [(1, 0, 104, 102)],
            [(1, 0, 104, 102), (2, 0, 102, 101), (10204, 0, 101, 99)],
        ):
            m.evaluate(parts, edits, [(98, 102)], [100])
        self.assertTrue(all(row["counts"]["weeks"] == 1 for row in parts.values()))
        row = parts["eligible"]["arms"][m.PRIMARY]
        self.assertEqual((row["risk"], row["late"], row["suppressed"]), (1, 1, 1))

    def test_archive_costs_match_frozen_controls_in_each_panel(self):
        doc = m.read()
        ref = m.band.read()
        for selection in (m.MAIN, m.EXTRA):
            for size in m.SIZES:
                earlier = m.band.totals(ref, size, "all", selection)
                whole = m.totals(doc, size, selection)
                for key in ("hourly", "three", "band_long"):
                    for field in m.core.FIELDS:
                        self.assertEqual(
                            whole["arms"][key][field], earlier["arms"][key][field]
                        )
                for cohort in m.COHORTS:
                    seen = m.totals(doc, size, selection, cohort)
                    self.assertEqual(seen["episodes"], whole["episodes"])
                    for key in m.RULES:
                        row = seen["arms"][key]
                        self.assertEqual(
                            row["operations"], row["requests"] + row["sent"]
                        )
                        self.assertEqual(
                            row["paired_hourly"], whole["arms"][key]["paired_hourly"]
                        )
        doc["panels"]["2018"]["500"]["eligible"]["arms"][m.PRIMARY]["risk"] += 1
        with self.assertRaises(ValueError):
            m.check(doc)
