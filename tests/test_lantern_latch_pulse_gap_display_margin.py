import unittest
from itertools import product

from optional import lantern_latch_pulse_gap_display_margin as m


def trial(edits, n=1):
    row = m.blank()
    m.week(row, edits, [(78, 82)] * n, [80] * n)
    return row["arms"]


class DisplayMargin(unittest.TestCase):
    def test_exact_slack_and_jitter(self):
        arms = trial([(1, 0, 100, 80)])
        for wait, seconds in product(m.WINDOWS, m.LAGS):
            r = arms[f"band_{wait}"]["lag"][str(seconds)]
            meets = (wait + 10) * 60 + seconds <= 10800
            self.assertEqual(r["valid"], 1)
            self.assertEqual(r["within3h"], int(meets))
            self.assertEqual(r["paired_hourly"], int(meets))
            self.assertEqual(r["refresh_paired_hourly"], int(meets))
            self.assertEqual(r["lost_60"], int(not meets))
        self.assertEqual(arms["band_160"]["lag"]["601"]["refresh_lost_60"], 1)
        self.assertEqual(arms["band_150"]["lag"]["601"]["refresh_lost_60"], 0)

    def test_equal_totals_can_conceal_different_entries(self):
        # The first release under 60 min precedes the second entry. The
        # longer timer sees the brief second entry and misses the first.
        arms = trial(
            [
                (1, 0, 100, 80),
                (5000, 0, 80, 100),
                (9000, 1, 100, 80),
                (11000, 1, 80, 100),
            ],
            2,
        )
        for name in ("band_60", "band_160"):
            self.assertEqual(arms[name]["missed"], 1)
        longer = arms["band_160"]
        self.assertEqual((longer["gained_60"], longer["lost_60"]), (1, 1))
        r = longer["lag"]["600"]
        self.assertEqual((r["gained_60"], r["lost_60"]), (1, 1))

    def test_refresh_grouping_and_expiry(self):
        arms = trial(
            [(1, 0, 100, 80), (1, 1, 100, 80), (10801, 0, 80, 79), (10801, 1, 80, 100)],
            2,
        )
        r = arms["band_160"]["lag"]["600"]
        self.assertEqual((r["changed"], r["expired"]), (1, 1))
        self.assertEqual(
            (r["refresh_reads"], r["refresh_within3h"], r["within3h"]), (1, 1, 0)
        )
        self.assertEqual((r["refresh_lost_60"], r["lost_60"]), (1, 2))

    def test_censored_attempts_never_billed_or_credited(self):
        for arm in trial([(m.WEEK, 0, 100, 80)]).values():
            self.assertEqual(arm["lag"]["0"]["valid"], 1)
            for sec in m.LAGS[1:]:
                r = arm["lag"][str(sec)]
                self.assertEqual(
                    (r["censored"], r["refresh_valid"], r["refresh_reads"]), (1, 0, 0)
                )

    def test_pin_and_counts(self):
        doc = m.read()
        for years, size in product((m.MAIN, m.EXTRA), m.SIZES):
            arms = m.totals(doc, size, years)["arms"]
            for arm in arms.values():
                for sec, r in arm["lag"].items():
                    baseline = arms["band_60"]["lag"][sec]
                    for p in ("", "refresh_"):
                        self.assertEqual(
                            r[p + "within3h"] + r[p + "lost_60"],
                            baseline[p + "within3h"] + r[p + "gained_60"],
                        )
                        self.assertEqual(
                            r[p + "hourly_10x"],
                            r[p + "hourly_95"]
                            and 10 * r[p + "operations"] <= arms["hourly"]["requests"],
                        )
