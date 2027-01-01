import unittest
from itertools import product

from optional import lantern_latch_pulse_gap_window_matched as m


def trial(path, opening=90):
    r = m.blank()
    edits = []
    last = opening
    for t, value in path:
        edits.append((t, 0, last, value))
        last = value
    m.week(r, edits, [100], [opening])
    return r


class MatchedWindow(unittest.TestCase):
    def test_hidden_restore_and_same_price(self):
        r = trial([(1, 80), (3000, 92), (4000, 80)])
        self.assertEqual((r["both"], r["only_B"], r["neither"]), (1, 1, 0))
        self.assertEqual(r["arms"]["A"]["strict"], 1)
        self.assertEqual(r["arms"]["B"]["strict"], 2)
        self.assertEqual(r["arms"]["C"]["repeated"], 0)

    def test_extra_drop_vs_reentry_when_last_price_identical(self):
        r = trial([(1, 80), (3000, 78)])
        self.assertEqual(r["target"], 1)
        self.assertEqual(r["arms"]["B"]["candidates"], 1)
        self.assertEqual(r["arms"]["C"]["repeated"], 1)
        self.assertEqual(r["arms"]["C"]["irrelevant"], 0)
        carry = trial([(1, 79), (3000, 78)], 80)
        self.assertEqual(carry["target"], 0)
        c = carry["arms"]["C"]
        self.assertEqual((c["irrelevant"], c["repeated"], c["opening"]), (1, 1, 2))

    def test_blocked_updates_memory_and_observed_rise_resets_it(self):
        blocked = trial([(1, 80), (2704, 79), (3000, 90), (4000, 80)])
        self.assertEqual(blocked["arms"]["A"]["blocked"], 1)
        self.assertEqual(blocked["arms"]["A"]["attempts"], 0)
        self.assertEqual(blocked["only_B"], 1)
        restored = trial([(1, 80), (3000, 78), (3010, 95), (6000, 80)])
        self.assertEqual(restored["publications"], 3)
        self.assertEqual(restored["arms"]["A"]["attempts"], 2)

    def test_no_identity_credit_for_expired_origin_or_close(self):
        expired = trial([(1, 80), (2000, 90)])
        self.assertEqual(expired["neither"], 1)
        self.assertEqual(expired["arms"]["B"]["attempts"], 0)
        closed = trial([(m.WEEK - 5, 80)])
        for side in closed["arms"].values():
            self.assertEqual(side["blocked"], 1)
            self.assertEqual(side["attempts"], 0)

    def test_publications_of_other_items_do_not_refresh_memory(self):
        r = m.blank()
        m.week(
            r,
            [(1, 0, 90, 80), (3000, 0, 80, 90), (4000, 1, 90, 80), (7000, 0, 90, 80)],
            [100, 100],
            [90, 90],
        )
        self.assertEqual(r["publications"], 3)
        self.assertEqual(r["items"], 3)
        self.assertEqual(r["arms"]["A"]["strict"], 2)
        self.assertEqual(r["arms"]["B"]["strict"], 3)
        self.assertEqual(r["only_B"], 1)

    def test_paired_lift_and_excess_attempts(self):
        doc = m.read()
        for fuel, target, extra, redundant in (
            ("diesel", 25082, 5084, 5632),
            ("SP95", 7345, 1283, 1771),
        ):
            r = m.totals(doc, fuel)
            self.assertEqual((r["target"], r["only_B"]), (target, extra))
            c = r["arms"]["C"]
            self.assertEqual(c["attempts"] - c["valid"], redundant)
            self.assertLessEqual(c["opening"], redundant)

    def test_three_arms_share_counterfactual_denominator(self):
        d = m.read()
        for fuel, y in product(m.FUELS, m.YEARS):
            r = m.totals(d, fuel, (y,))
            a, b, c = (r["arms"][arm] for arm in "ABC")
            self.assertEqual(r["only_A"], 0)
            self.assertEqual(a["strict"] + r["only_B"], b["strict"])
            self.assertEqual(c["valid"], b["valid"])
            self.assertEqual(
                c["attempts"] - b["attempts"], c["repeated"] + c["irrelevant"]
            )
