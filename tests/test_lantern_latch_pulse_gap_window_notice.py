"""Independent clocks, small paths and historical comparisons for fixed lead time."""

import unittest
from itertools import product

from optional import lantern_latch_pulse_gap_window_notice as notice


def trial(edits):
    result = notice.blank()
    notice.week(result, edits, [(78, 82)], [80])
    return result["leads"]


class TestWindowNotice(unittest.TestCase):
    def test_unseen_request_cannot_extend_or_shorten_deadline(self):
        full = ([1, 2, 4, 8, 100], [90, 80, 78, 90, 80, 81])
        for at in range(20):
            known = sum(t <= at for t in full[0])
            prefix = full[0][:known], full[1][: known + 1]
            for lead in notice.LEADS:
                self.assertEqual(
                    notice.quote(full, at, lead), notice.quote(prefix, at, lead)
                )
        self.assertEqual(notice.quote(full, 0, 5), (90, 5))
        self.assertEqual(notice.quote(full, 5, 5), (90, 6))
        self.assertEqual(notice.quote(full, 6, 5), (80, 7))
        self.assertEqual(notice.quote(full, 8, 5), (78, 9))
        # The next request will actually be at 100. At 14 the upper bound
        # is still 19 and cannot be extended to 105.
        self.assertEqual(notice.quote(full, 14, 5), (80, 19))

    def test_exhaustive_dense_price_clock(self):
        for path in product((75, 80, 95), repeat=5):
            desired = [90, *path]
            changes = [t for t in range(1, 6) if desired[t] != desired[t - 1]]
            sparse = changes, [90] + [desired[t] for t in changes]
            for lead in notice.LEADS:
                # Shift a dense sequence directly. Walk through the time all
                # queued edits have taken effect, then the paths coincide.
                target = desired + [desired[-1]] * lead
                visible = [90] * lead + desired
                pairs = list(zip(visible, target, strict=True))
                self.assertEqual(
                    notice.distortion(sparse, lead),
                    (sum(a > b for a, b in pairs), sum(a < b for a, b in pairs)),
                )
                for at, price in enumerate(visible):
                    until = next(
                        (t + lead for t in changes if t <= at < t + lead), at + lead
                    )
                    self.assertEqual(notice.quote(sparse, at, lead), (price, until))

    def test_cutoff_and_deferred_edits(self):
        end = notice.WEEK
        path = ([end - 5, end - 4, end], [90, 80, 95, 78])
        self.assertEqual(notice.distortion(path, 5), (1, 4))
        self.assertEqual(notice.quote(path, end - 1, 5), (90, end))
        self.assertEqual(notice.quote(path, end, 5), (80, end))
        r = trial([(end - 5, 0, 90, 80), (end - 4, 0, 80, 95), (end, 0, 95, 78)])["5"]
        self.assertEqual((r["tail"], r["deferred_entries"]), (2, 1))
        self.assertEqual(
            (r["timely"], r["short"], r["requests"], r["sent"]), (1, 0, 1, 1)
        )
        # The original close sees the second episode at a different price.
        self.assertEqual(r["arms"]["band_150"]["same"], 0)

    def test_frozen_and_rescheduled_reads(self):
        # Original read at 9601 sees 79, while the commitment still shows
        # 80. The shifted read at 9606 sees the second change applied.
        leads = trial([(1, 0, 90, 80), (9601, 0, 80, 79)])
        r = leads["5"]
        self.assertEqual(r["arms"]["band_150"]["same"], 0)
        self.assertEqual((r["timely"], r["long_500"], r["strict_long_500"]), (1, 1, 1))
        self.assertEqual(leads["4"]["long"], 1)
        self.assertEqual(leads["4"]["long_500"], 0)
        self.assertEqual(leads["1"]["short"], 1)
        self.assertEqual(leads["1"]["short_500"], 0)

    def test_original_end_and_queued_edit_boundaries(self):
        # At the delayed read 9606 the price will be held for 3s only.
        r = trial([(1, 0, 90, 80), (9604, 0, 80, 90)])["5"]
        self.assertEqual((r["paired_short"], r["strict_short"], r["long"]), (1, 0, 0))
        # Ending at the shifted read itself is already too late.
        r = trial([(1, 0, 90, 80), (9601, 0, 80, 90)])["5"]
        self.assertEqual(r["timely"], 0)

    def test_final_dispatch_excludes_arrivals_at_close(self):
        t = notice.WEEK - 9605
        edge = trial([(t, 0, 90, 80)])["5"]
        self.assertEqual((edge["sent"], edge["requests"], edge["short"]), (1, 1, 0))
        near = trial([(t - 1, 0, 90, 80)])["5"]
        self.assertEqual(
            (near["requests"], near["short"], near["short_500"]), (2, 1, 0)
        )

    def test_pinned_comparison_on_the_same_frozen_observations(self):
        doc = notice.read()
        baseline = notice.grid.read()
        self.assertEqual(len(doc["panels"]), 8)
        self.assertEqual(notice.LEADS, (1, 4, 5, 10, 30, 60))
        # Count long windows after 500 ms preparation at identical original
        # reads. Keep the separate rescheduled and paired denominators.
        cases = (
            (notice.MAIN, 100, 624992, 22486, 22323, 9844, 16080, 22188, 22201, 22199),
            (notice.MAIN, 500, 624992, 22486, 22336, 9908, 16224, 22196, 22218, 22217),
            (notice.EXTRA, 100, 74349, 2705, 2666, 1368, 1980, 2662, 2662, 2662),
            (notice.EXTRA, 500, 74349, 2705, 2670, 1464, 2024, 2664, 2665, 2664),
        )
        for (
            years,
            n,
            edits,
            episodes,
            timely,
            g5,
            g10,
            frozen,
            shifted,
            paired,
        ) in cases:
            r = notice.totals(doc, n, years)
            old = notice.grid.totals(baseline, n, years)
            self.assertEqual(
                (r["edits"], r["episodes"], r["arms"]["band_150"]),
                (edits, episodes, timely),
            )
            self.assertEqual(r["edits"], old["edits"])
            self.assertEqual(timely, old["arms"]["band_150"]["timely"])
            for seconds, expected in (("5", g5), ("10", g10)):
                self.assertEqual(
                    old["grids"][seconds]["arms"]["band_150"]["long_500"], expected
                )
            lead = r["leads"]["5"]
            self.assertEqual(lead["arms"]["band_150"]["long_500"], frozen)
            self.assertEqual(
                (lead["long_500"], lead["strict_long_500"]), (shifted, paired)
            )
            self.assertEqual(
                (lead["tail"], lead["deferred_entries"]),
                (239, 26) if years == notice.MAIN else (23, 0),
            )
