"""Synthetic on-disk scheduling and pinned subset checks, no live transport."""

import unittest

from optional import lantern_latch_pulse_gap_window_recheck_trace as trace
from tools.sale_times import Invalid


def clock(start, n=10):
    return [[1000 * (day * 86400 + start + i) for i in range(n)] for day in range(7)]


def run(edits, primary=7200, backup=3600):
    return trace.week(edits, [100] * 10, [90] * 10, 4, clock(primary), clock(backup))


class Trace(unittest.TestCase):
    def test_one_item_only_and_no_repeat(self):
        counts = run([(22000, 0, 90, 80)])
        arms = counts["policies"]
        self.assertEqual(
            (counts["others"], counts["notices"], counts["remembered"]), (9, 1, 1)
        )
        self.assertEqual(counts["consumed"], 1)
        self.assertEqual(counts["cap_pairs"], 70)
        self.assertEqual([arms[k]["reads"] for k in trace.POLICIES], [70, 10, 1, 1, 0])
        self.assertEqual([arms[k]["strict"] for k in trace.POLICIES], [1, 1, 1, 1, 0])
        self.assertEqual(arms["item"]["backup"], 1)
        self.assertEqual(arms["none"]["lost"], 1)

    def test_only_public_marker_no_private_opportunity(self):
        counts = run([(22000, 0, 90, 82)])
        self.assertEqual(
            (counts["target"], counts["remembered"], counts["consumed"]), (0, 1, 1)
        )
        self.assertEqual(counts["policies"]["item"]["attempts"], 0)

    def test_recovery_supersedes_stale_price(self):
        counts = run([(22000, 0, 90, 80), (24000, 0, 80, 90)])
        self.assertEqual(counts["consumed"], 1)
        self.assertEqual(counts["policies"]["item"]["attempts"], 0)
        self.assertGreater(counts["bytes_fresh"], 0)

    def test_real_request_reserves_time_to_show(self):
        # Return at 25,200 s, trigger at 14,400 s plus delta.
        for delta, expected in ((0, (0, 0)), (1, (1, 0)), (4, (1, 0)), (5, (1, 1))):
            counts = run([(14395 + delta, 0, 90, 80)])
            policies = counts["policies"]
            self.assertEqual(
                (policies["model"]["reads"], policies["item"]["reads"]), expected
            )
            self.assertEqual(counts["expired_margin"], expected[0] - expected[1])
            self.assertEqual(policies["item"]["lost"], 0)

    def test_same_tick_is_not_its_own_trigger(self):
        counts = run([(25195, 0, 90, 80)])
        self.assertEqual(counts["consumed"], 0)
        self.assertEqual(counts["policies"]["item"]["strict"], 1)
        self.assertEqual(counts["policies"]["item"]["after_return"], 0)

    def test_other_product_cannot_extend_an_older_timer(self):
        counts = run([(12200, 0, 90, 80), (22000, 1, 90, 80)])
        self.assertEqual(counts["remembered"], 2)
        self.assertEqual(counts["consumed"], 1)
        self.assertEqual(counts["policies"]["item"]["strict"], 1)
        self.assertEqual(counts["policies"]["group"]["reads"], 10)

    def test_week_close_cannot_start_a_fresh_notice(self):
        counts = run([(604795, 0, 90, 80)])
        self.assertEqual(counts["target"], 1)
        self.assertEqual(counts["notices"], 0)
        self.assertTrue(all(row["strict"] == 0 for row in counts["policies"].values()))

    def test_common_guarantee_can_force_an_extra_read(self):
        counts = run(
            [(24595, 0, 90, 80), (24595, 1, 90, 77), (24599, 1, 77, 76)], 3600, 25000
        )
        self.assertEqual(counts["notices"], 1)
        self.assertEqual(
            (counts["short"], counts["extra_flags"], counts["public_clipped"]),
            (2, 1, 1),
        )
        self.assertEqual(counts["extra_requested"], 1)
        self.assertEqual(counts["policies"]["item"]["strict"], 2)
        self.assertEqual(counts["policies"]["item"]["lost"], 0)

    def test_unknown_later_change_is_not_in_notice(self):
        edits = [(2, 0, 90, 80), (6, 0, 80, 79)]
        self.assertEqual(
            trace.ledger([90], edits, 7000), trace.ledger([90], edits[:1], 7000)
        )
        paths = trace.b.history(edits, [80], [90])
        self.assertEqual(trace.group_firm(7000, [0], paths), 11000)
        self.assertEqual(trace.group_firm(11000, [0], paths), 16000)

    def test_no_outage_overlap(self):
        counts = run([(22000, 0, 90, 80)], 3600, 25200)
        self.assertEqual(
            (counts["consumed"], counts["missed"], counts["cap_pairs"]), (0, 0, 0)
        )
        self.assertEqual(counts["policies"]["item"]["strict"], 1)

    def test_cached_totals_and_mutation(self):
        doc = trace.read()
        counts = trace.totals(doc)
        self.assertEqual((counts["weeks"], counts["watches"]), (20, 2000))
        self.assertEqual((counts["cap_pairs"], counts["consumed"]), (7752, 15))
        self.assertEqual((counts["target"], counts["remembered"]), (196, 21))
        policies = counts["policies"]
        self.assertEqual(
            [policies[k]["reads"] for k in trace.POLICIES], [7752, 216, 15, 15, 0]
        )
        for key in ("all", "group", "item", "model"):
            row = policies[key]
            self.assertEqual((row["strict"], row["gained"], row["lost"]), (194, 0, 0))
        self.assertEqual(policies["none"]["lost"], 13)
        doc["weeks"]["4"]["consumed"] += 1
        with self.assertRaises(Invalid):
            trace.check(doc)
