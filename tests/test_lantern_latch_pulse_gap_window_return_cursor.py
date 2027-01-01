import unittest
from itertools import product

from optional import lantern_latch_pulse_gap_window_return_cursor as c


def trial(edits, n=100):
    r = c.blank()
    c.week(r, edits, [100] * n, [90] * n, "2025", 0, 4)
    return r


class CursorRecovery(unittest.TestCase):
    def test_streaming_boundaries_and_future_updates(self):
        t = 15_000_000
        at = t - 3 * c.engine.HOUR
        gaps = [(t - 10000, t)]
        updates = [(at - 1, 1), (at, 2), (t - 10000, 3), (t, 3), (t, 4), (t + 1, 5)]
        notices = [(t - 11001, 1), (t - 11000, 2), (t - 1000, 3), (t, 4), (t + 1, 5)]
        _, r = next(c.routing(updates, notices, gaps))
        self.assertEqual(r, {"recent": {2, 3, 4}, "offline": {3}, "missed": {2, 3}})
        self.assertEqual(r, next(c.routing(updates[:-1], notices[:-1], gaps))[1])

    def test_no_activity_still_pays_for_every_reconnect(self):
        row = trial([])
        self.assertEqual((row["scope_weeks"], row["base"]), (10, 101))
        for g in row["gaps"].values():
            self.assertEqual(
                (g["checks"], g["scope_checks"], g["full"]), (700, 70, 808)
            )
            for arm in g["strategies"].values():
                self.assertEqual(
                    (arm["fresh"], arm["sources"], arm["scopes"]), (0, 0, 0)
                )

    def test_empty_public_update_charges_entire_group(self):
        # 82 passed a public cutoff but not this device's private threshold.
        g = trial([(21000, 0, 90, 82)])["gaps"]["120"]
        for k in c.STRATEGIES:
            a = g["strategies"][k]
            self.assertEqual((a["fresh"], a["empty"], a["attempts"]), (10, 10, 0))

    def test_pre_disconnect_crossing_and_not_yet_published(self):
        # Offline 19,560..26,760. Item 0 crossed before the gap, item 1
        # crosses inside but its normal batch reaches us too late.
        g = trial([(18000, 0, 90, 80), (26400, 1, 90, 80), (27030, 1, 80, 90)])["gaps"][
            "120"
        ]
        recent, offline, missed = (g["strategies"][k] for k in c.STRATEGIES)
        self.assertEqual((g["held"], g["restored"]), (0, 2))
        self.assertEqual(
            (recent["new"], recent["recovered"], recent["fresh"]), (1, 1, 10)
        )
        self.assertEqual((offline["strict"], missed["strict"]), (2, 2))
        separate = trial(
            [(18000, 0, 90, 80), (26400, 10, 90, 80), (27030, 10, 80, 90)]
        )["gaps"]["120"]
        recent, offline, missed = (separate["strategies"][k] for k in c.STRATEGIES)
        self.assertEqual(
            (recent["strict"], recent["sources"], recent["scopes"]), (2, 1, 2)
        )
        self.assertEqual((offline["strict"], missed["strict"]), (1, 1))
        self.assertEqual((offline["recovered"], missed["new"]), (0, 0))

    def test_one_write_per_scope_and_instant(self):
        row = trial([(21000, 0, 90, 80), (21000, 5, 90, 80), (21000, 10, 90, 80)])
        self.assertEqual((row["updates"], row["batch_updates"]), (2, 2))
        a = row["gaps"]["120"]["strategies"]["recent"]
        self.assertEqual((a["return_attempts"], a["empty"]), (3, 17))

    def test_all_annual_targets_and_costs(self):
        doc = c.read()
        for y, f in product(c.YEARS, c.FUELS):
            row = c.totals(doc, f, (y,))
            for g in row["gaps"].values():
                a = g["strategies"]["recent"]
                self.assertEqual(a["strict"], g["restored"])
                self.assertEqual((a["lost_full"], a["new_full"]), (0, 0))
                self.assertEqual(a["pull"], a["push"] + g["checks"])
                self.assertEqual(a["shared_work"], a["pull_scopes"] + row["updates"])
                self.assertEqual(
                    a["device_work"], a["push_unshared"] + g["checks"] + row["updates"]
                )
                self.assertEqual(
                    a["pull_work"], a["pull"] + g["checks"] + row["updates"]
                )
