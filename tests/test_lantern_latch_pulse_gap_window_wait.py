import unittest
from itertools import product

from optional import lantern_latch_pulse_gap_window_wait as w


def trial(edits, n=1):
    row = w.blank()
    w.week(row, edits, [(78, 82)] * n, [80] * n)
    return row


class WaitComparison(unittest.TestCase):
    def test_short_opportunity_ends_before_publication(self):
        r = trial([(1700, 0, 90, 80), (3077, 0, 80, 90)])
        self.assertEqual(r["target"], 1)
        self.assertEqual(r["waits"]["20"]["strict"], 1)
        self.assertEqual(r["waits"]["45"]["useful"], 0)
        for x in r["waits"].values():
            self.assertEqual((x["sent"], x["requests"], x["with_origin"]), (1, 1, 3))

    def test_exact_timer_boundary_and_public_start(self):
        # First drop is public, but not a personal entry. The next one
        # lands exactly on the timer boundary. One second later is separate.
        r = trial([(1, 0, 90, 82), (1201, 1, 90, 79), (1202, 2, 90, 80)], 3)
        short = r["waits"]["20"]
        long = r["waits"]["45"]
        self.assertEqual((short["sent"], long["sent"]), (2, 1))
        self.assertEqual((short["strict"], long["strict"]), (2, 2))
        self.assertEqual((short["items"], long["items"]), (3, 3))

    def test_expired_and_reentered_in_same_batch(self):
        row = trial([(1, 0, 90, 80), (3, 0, 80, 99), (7, 0, 99, 80)])
        self.assertEqual((row["episodes"], row["target"]), (2, 1))
        for x in row["waits"].values():
            self.assertEqual((x["useful"], x["strict"], x["local"]), (1, 1, 1))

    def test_close_no_attempt_and_blocked_queue(self):
        row = trial([(w.WEEK - 5, 0, 90, 80)])
        self.assertEqual(row["target"], 1)
        for x in row["waits"].values():
            self.assertEqual((x["strict"], x["operations"]), (0, 2))
        short = trial([(1, 0, 90, 80), (1204, 0, 80, 90)])["waits"]["20"]
        self.assertEqual((short["requests"], short["local"], short["fresh"]), (2, 0, 0))

    def test_settings_rejects_single_year_failure(self):
        doc = {"panels": {}}
        for y in w.YEARS:
            row = w.blank()
            row.update(target=100, hourly_reads=1000)
            doc["panels"][y] = {"100": row}
            for k in row["waits"]:
                row["waits"][k].update(strict=95, operations=100, with_origin=101)
        doc["panels"]["2018"]["100"]["waits"]["20"]["strict"] = 94
        doc["panels"]["2019"]["100"]["waits"]["45"]["operations"] = 101
        self.assertEqual(w.settings(doc)["shortest"], 60)
        self.assertEqual(w.settings(doc)["cheapest"], 60)
        self.assertIsNone(w.settings(doc, metric="with_origin")["shortest"])

    def test_all_years_must_pass_separately(self):
        doc = w.read()
        self.assertEqual(
            w.settings(doc), {"passing": [20, 45], "shortest": 20, "cheapest": 45}
        )
        aggregate = w.totals(doc, 100, w.YEARS)["waits"]["45"]
        self.assertTrue(aggregate["with_origin_10x"])
        self.assertFalse(w.settings(doc, 100, "with_origin")["passing"])
        self.assertFalse(w.settings(doc, 500)["passing"])
        self.assertFalse(w.settings(doc, 100, "operations", 100)["passing"])

    def test_pinned_annual_counts_and_reference(self):
        doc = w.read()
        previous = w.prior.read()
        for y, n in product(w.YEARS, w.SIZES):
            r = w.totals(doc, n, (y,))
            old = w.prior.totals(previous, n, (y,))
            b = r["waits"]["150"]
            self.assertEqual(
                {k: b[k] for k in old["delays"]["500"]["packet"]},
                old["delays"]["500"]["packet"],
            )
            for candidate in r["waits"].values():
                for metric, m in product(("operations", "with_origin"), (10, 100)):
                    ok = (
                        candidate["strict"] * 100 >= r["target"] * 95
                        and r["target"] > 0
                        and m * candidate[metric] <= r["hourly_reads"]
                    )
                    self.assertEqual(candidate[f"{metric}_{m}x"], ok)
            if y == "2018":
                self.assertEqual(
                    [r["waits"][str(v)]["strict"] for v in w.WAITS],
                    [41, 40, 38, 35, 35, 35],
                )
