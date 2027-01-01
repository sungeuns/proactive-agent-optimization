import unittest
from itertools import product

from optional import lantern_latch_pulse_gap_window_return as r


def trial(path, n=1):
    row = r.blank()
    opening = [90] * n
    edits = []
    b = 90
    for t, a in path:
        edits.append((t, 0, b, a))
        b = a
    r.week(row, edits, [100] * n, opening, "2025", 0, 4)
    return row


class OfflineReturn(unittest.TestCase):
    def test_phase_and_empty_calls(self):
        # Each catalog's 7 recovery publications are shared. Devices pay all
        # 7, including if no watched item ever changed.
        row = trial([], 100)
        starts = []
        for duration in r.GAPS:
            times = r.schedule("2025", 0, 4, duration)
            starts.append([a for a, b in times])
            self.assertEqual(len(times), 7)
            self.assertTrue(all(b - a == duration * 60000 for a, b in times))
            g = row["gaps"][str(duration)]
            self.assertEqual(
                (g["checks"], g["empty"], g["shared_checks"]), (700, 700, 7)
            )
            self.assertEqual((g["operations"], g["unshared"]), (808, 1501))
        self.assertEqual(starts[0], starts[1])
        self.assertEqual(starts[0], starts[2])
        self.assertEqual(r.schedule("2025", 0, 4, 120)[0], (19560000, 26760000))

    def test_same_price_return_between_checks(self):
        row = trial([(100, 80), (17700, 95), (18000, 80)])
        self.assertEqual(row["strict"], 2)
        q = row["gaps"]["120"]
        self.assertEqual(q["dropped"], 1)
        self.assertEqual(q["empty"], 6)
        a = q["arms"]
        self.assertEqual((a["hold"]["strict"], a["return"]["strict"]), (1, 2))
        self.assertEqual((a["return"]["recovered"], a["return"]["new"]), (1, 0))
        self.assertEqual((a["price"]["strict"], a["hybrid"]["strict"]), (1, 1))

    def test_before_batch_and_earlier_than_expiry(self):
        r1 = trial([(26400, 80)])["gaps"]["120"]["arms"]
        self.assertEqual((r1["return"]["attempts"], r1["return"]["duplicates"]), (1, 1))
        self.assertEqual(r1["hybrid"]["repeated"], 1)
        r2 = trial([(26400, 80), (27030, 99)])
        self.assertEqual((r2["strict"], r2["target"]), (0, 1))
        new = r2["gaps"]["120"]["arms"]["return"]
        self.assertEqual((new["recovered"], new["new"]), (0, 1))

    def test_boundary_and_queued_prices(self):
        # A request at the first offline second cannot be credited using the
        # old publication on return. The delayed effective crossing is live.
        q = trial([(19560 - 2706, 80)])["gaps"]["120"]
        self.assertEqual((q["dropped"], q["arms"]["return"]["recovered"]), (1, 1))
        q = trial([(26760 - 2705, 80)])["gaps"]["120"]
        self.assertEqual((q["dropped"], q["arms"]["return"]["duplicates"]), (0, 1))
        r1 = trial([(18000, 80), (26758, 89)])["gaps"]["120"]
        self.assertEqual(r1["arms"]["return"]["return_blocked"], 1)
        self.assertEqual(r1["arms"]["return"]["strict"], 0)
        self.assertEqual(
            trial([(18000, 80)])["gaps"]["360"]["arms"]["return"]["strict"], 0
        )

    def test_quote_prefix_and_lookback(self):
        before = [(1, 0, 90, 80)]
        old = r.history(before, [80], [90])[0]
        new = r.history(before + [(12000, 0, 80, 86)], [80], [90])[0]
        for t in (6000, 10806000, 10807000):
            self.assertEqual(
                r.recovery(t, 0, old, (78, 82), 80), r.recovery(t, 0, new, (78, 82), 80)
            )
        self.assertEqual(r.recovery(10806000, 0, old, (78, 82), 80)[3], 6000)
        self.assertIsNone(r.recovery(10807000, 0, old, (78, 82), 80)[3])

    def test_public_group_device_fees_remain_paid_during_disconnect(self):
        q = trial([(18000, 80)], 100)
        # The first affected topic contains ten subscribers. Only one
        # watched item crossed while all devices still paid for recovery.
        self.assertEqual(q["deliveries"], 10)
        g = q["gaps"]["120"]
        self.assertEqual(g["dropped"], 10)
        self.assertEqual((g["checks"], g["empty"]), (700, 699))
        self.assertEqual(g["operations"], q["base"] + 707)
        self.assertEqual(g["arms"]["return"]["recovered"], 1)

    def test_pinned_baselines(self):
        doc = r.read()
        for fuel, year in product(r.FUELS, r.YEARS):
            row = r.totals(doc, fuel, (year,))
            for q in row["gaps"].values():
                a = q["arms"]["return"]
                self.assertEqual(
                    q["empty"], q["checks"] - a["return_attempts"] - a["return_blocked"]
                )
                self.assertEqual(row["strict"] + a["new"], a["strict"] + a["lost"])
                self.assertEqual(
                    a["operations"],
                    row["base"] + 7 * (row["weeks"] + row["item_weeks"]),
                )
                self.assertFalse(a["hourly_100x"])
