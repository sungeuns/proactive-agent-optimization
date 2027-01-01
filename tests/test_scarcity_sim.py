"""Check chronology by hand, with a tiny exhaustive oracle and saved aggregates."""

import itertools
import json
import unittest
from dataclasses import replace

from optional import scarcity_sim as s


def world(people, outside=(), missing=()):
    return s.World(
        tuple(people),
        tuple(range(len(people))),
        outside,
        bytes(int(i not in missing) for i in range(601)),
    )


TWO = s.Case(k=1, n=2, outside=0, lag=0, loss=0)


class ScarcityTiming(unittest.TestCase):
    def test_quote_does_not_lock_stock_until_display(self):
        w = world([10, 20], (8,))
        r, seen, won = s.replay(TWO, w, "all")
        self.assertEqual((seen, won), ({0, 1}, set()))
        self.assertEqual((r["empty"], r["lost"], r["other"]), (2, 2, 1))
        # If the last unit went by the quote check, do not show anything.
        stopped = s.replay(TWO, replace(w, outside=(7,)), "pass")[0]
        self.assertEqual(
            (stopped["shown"], stopped["rejected"], stopped["public"]), (0, 1, 1)
        )

    def test_end_excluded_and_no_quote_without_display_time(self):
        w = world([10, 10])
        for end, expected in [(10, (0, 0, 0)), (20, (1, 0, 1)), (21, (1, 1, 0))]:
            r = s.replay(replace(TWO, end=end), w, "top")[0]
            self.assertEqual((r["quotes"], r["won"], r["late"]), expected)

    def test_explicit_pass_is_not_a_sale(self):
        w = world([-10, 10])
        case = replace(TWO, end=46)
        r, seen, won = s.replay(case, w, "pass")
        self.assertEqual(
            (r["when"], r["won"], r["lead"], r["http"]), (10 + 35, 1, 1, 10)
        )
        self.assertEqual((seen, won), ({0, 1}, {1}))
        self.assertEqual(s.replay(case, w, "timer")[0]["won"], 0)

    def test_missing_never_permits_a_display_until_retry(self):
        # Display at 10, decline at 20, lost reply 25, retry emitted 45, arrives 50.
        w = world([-10, 10], missing={25})
        r = s.replay(TWO, w, "pass")[0]
        self.assertEqual((r["refresh"], r["when"], r["won"]), (2, 70, 1))
        r = s.replay(replace(TWO, end=60), w, "pass")[0]
        self.assertEqual((r["refresh"], r["shown"], r["won"]), (1, 1, 0))

    def test_missed_sellout_causes_rejected_quote(self):
        w = world([-10, 10], (22,))
        fresh = s.replay(TWO, w, "pass")[0]
        delayed = s.replay(replace(TWO, lag=10), w, "pass")[0]
        self.assertEqual((fresh["quotes"], fresh["shown"]), (1, 1))
        self.assertEqual(
            (delayed["stale"], delayed["rejected"], delayed["shown"]), (1, 1, 1)
        )

    def test_recheck_zero_cancels_a_scheduled_retry_before_emission(self):
        # t=25 launches quote. t=31 misses the next response. t=32 rejects
        # that quote, so the retry due at t=51 may no longer be sent.
        w = world([-10, -16, 10, 10], (28, 28), missing={31})
        m = s.replay(replace(TWO, n=4, k=2), w, "pass")[0]
        self.assertEqual((m["refresh"], m["missing"], m["rejected"]), (2, 1, 1))

    def test_expired_slot_does_not_revoke_earlier_offer(self):
        case = replace(TWO, slot=20)
        for first, winner in [(40, 0), (45, 0), (50, 1)]:
            r, seen, won = s.replay(case, world([first, 10]), "pass")
            self.assertEqual((seen, won), ({0, 1}, {winner}))
            self.assertEqual(
                (r["past_slot_won"], r["past_slot_lost"]), (1 - winner, winner)
            )
        tied = replace(world([45, 10]), ties=(1, 0))
        self.assertEqual(s.replay(case, tied, "pass")[2], {1})
        external = replace(tied, outside=(55,))
        self.assertEqual(s.replay(case, external, "pass")[2], set())

    def test_tiny_exhaustive_bound_on_wins(self):
        # With unlimited parallel checking and monotonically falling stock, moving
        # every interested person's opportunity earlier cannot reduce total wins.
        case = replace(TWO, n=3, k=2, slot=20, end=100)
        for delays in itertools.product((-10, 0, 10, 75), repeat=3):
            for outside in ((), (5, 5), (20,), (35, 75)):
                w = world(delays, outside)
                ordered = sorted(
                    [(10 + d, 1) for d in delays if d > 0] + [(t, 0) for t in outside]
                )
                upper = sum(x for _, x in ordered[: case.k])
                for key in s.MODES:
                    r, seen, winners = s.replay(case, w, key)
                    self.assertTrue(winners <= seen)
                    self.assertEqual(r["won"] + r["other"] + r["left"], 2)
                    self.assertLessEqual(r["won"], upper)
                    if key == "all":
                        self.assertEqual(r["won"], upper)


class ScarcityResults(unittest.TestCase):
    def test_holdout_allocation(self):
        for total in range(40):
            chosen = [s.budget(total, 5, i, 7) for i in range(7)]
            self.assertEqual(sum(chosen), min(total, 35))
            self.assertLessEqual(max(chosen) - min(chosen), 1)

    def test_earlier_replacement_is_not_uniformly_better(self):
        w = s.sample(s.BASE, 804)
        a, seen_a, won_a = s.replay(s.BASE, w, "pass")
        b, seen_b, won_b = s.replay(s.BASE, w, "timer")
        self.assertEqual(seen_a, seen_b)
        self.assertEqual((len(won_a), len(won_b)), (2, 3))
        self.assertEqual((a["missing"], b["missing"]), (3, 0))

    def test_report_balance_and_mutations(self):
        for key in ("won", "shown", "public", "lost", "attempt", "http", "idle_quotes"):
            saved = json.loads(s.OUTPUT.read_text())
            self.assertTrue(s.verify(saved))
            saved["cases"]["base"]["arms"]["timer"][key] += 1
            with self.assertRaises(ValueError):
                s.verify(saved)

    def test_all_missing_and_ample_controls(self):
        offline = s.batch(s.CASES["blackout"], s.BLOCK)["arms"]
        self.assertEqual(offline["pass"]["won"], offline["top"]["won"])
        self.assertGreater(offline["pass"]["public"], offline["top"]["public"])
        ample = s.batch(s.CASES["ample"], s.BLOCK)["arms"]
        self.assertTrue(all(v == ample["all"] for v in ample.values()))
