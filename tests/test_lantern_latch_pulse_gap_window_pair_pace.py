"""Fixed clocks, changed public wait. Synthetic and pinned tests only."""

import unittest

from optional import lantern_latch_pulse_gap_window_pair_pace as w


class Pace(unittest.TestCase):
    @staticmethod
    def frames(edits):
        caps = [80, 80]
        bounds = [(78, 82)] * 2
        paths = w.b.history(edits, caps, [90, 90])
        raw = [(t * 1000, i, x, y) for t, i, x, y in edits]
        return {k: fn(raw, paths, bounds, caps) for k, fn in w.EVENTS.items()}

    def test_only_wait_changes(self):
        rows = self.frames([(100, 0, 90, 80), (400, 1, 90, 80)])
        self.assertEqual([v[0] for v in rows["0"]], [105000, 405000])
        self.assertEqual(len(rows["5"]), 1)
        self.assertEqual(rows["5"][0][:2], (405000, 2))
        self.assertEqual(rows["15"][0][:2], (1005000, 2))
        self.assertEqual(rows["45"][0][:2], (2805000, 2))
        self.assertEqual(w.pair.engine.WAIT, 2700000)
        for stream in rows.values():
            self.assertEqual(
                [z[3] for _, _, items in stream for z in items], [105000, 405000]
            )

    def test_simultaneous_and_no_future_price_leak(self):
        edits = [(50, 0, 90, 80), (50, 1, 90, 79)]
        baseline = self.frames(edits)["0"]
        self.assertEqual(len(baseline), 1)
        self.assertEqual(self.frames(edits + [(56, 0, 80, 90)])["0"], baseline)
        pending = self.frames(edits + [(54, 0, 80, 90)])["0"]
        self.assertEqual(pending[0][2][0][2], 59000)
        self.assertEqual(pending[0][2][0][1], 80)

    def test_public_packets_have_two_way_differences(self):
        # The first drop ends before the batch. A queued edit shortens the second promise.
        rows = self.frames(
            [
                (70000, 0, 90, 80),
                (70020, 0, 80, 90),
                (80000, 1, 90, 80),
                (80003, 1, 80, 79),
            ]
        )
        self.assertEqual(rows["45"][0][2][0][3], None)
        self.assertEqual(rows["0"][0][2][0][3], 70005000)
        self.assertEqual(rows["0"][1][2][0][2] - rows["0"][1][0], 3000)
        self.assertEqual(rows["45"][1][2][0][3], 80005000)

    def test_reference_all_schedules(self):
        args = (
            [
                (3000, 0, 90, 80),
                (6000, 0, 80, 90),
                (7000, 0, 90, 80),
                (50000, 8, 90, 80),
                (89000, 3, 90, 78),
                (89500, 3, 78, 79),
                (123456, 0, 80, 90),
                (123999, 0, 90, 78),
            ],
            [100] * 15,
            [90] * 15,
            "2022",
            2,
            12,
        )
        rows = w.blank()
        w.week(rows, *args)
        reference = w.q.blank()
        w.q.week(reference, *args)
        for k, r in reference["runs"].items():
            for name in w.FIXED:
                rows["45"]["runs"][k][name] = r[name]
            for row in rows.values():
                dest = row["runs"][k]
                self.assertEqual(dest["fresh"], r["fresh"])
                self.assertEqual(
                    dest["strict"], r["strict"] + dest["gained"] - dest["lost"]
                )
        self.assertEqual(w.project(rows["45"]), reference)

    def test_quiet_week_still_pays_close(self):
        rows = w.blank()
        w.week(rows, [(100, 0, 90, 95)], [100] * 10, [90] * 10, "2022", 2, 12)
        for r in rows.values():
            self.assertEqual((r["item_weeks"], r["base"], r["writes"]), (10, 11, 0))

    def test_annual_targets_and_physical_limits(self):
        doc = w.read()
        full = [w.totals(doc, f, (y,))["waits"]["0"] for f in w.FUELS for y in w.YEARS]
        failing = set()
        cells = 0
        for row in full:
            for index, run in enumerate(row["seeds"]):
                self.assertEqual(run["lost"], 0)
                self.assertLessEqual(run["strict"], run["oracle"])
                self.assertLessEqual(10 * run["coord"], row["hourly"])
                if 100 * run["strict"] < 95 * row["target"]:
                    failing.add(index)
                    cells += 1
                    self.assertLess(100 * run["oracle"], 95 * row["target"])
        self.assertEqual((cells, len(failing)), (12, 9))

    def test_pooled_thresholds_distinguish_costs(self):
        doc = w.read()
        for fuel in w.FUELS:
            v = w.totals(doc, fuel)["waits"]["0"]
            self.assertEqual((v["count"], v["pass95"], v["pass10"]), (32, 32, 32))
            self.assertEqual((v["price95"], v["status10"], v["pass100"]), (0, 0, 0))
            for r in v["seeds"]:
                self.assertLess(v["three"], 10 * r["coord"])
                self.assertLess(v["selective"], r["coord"])

    def test_pinned_fixed_comparison(self):
        doc = w.read()
        for f in w.FUELS:
            r = w.totals(doc, f)
            control = r["waits"]["45"]
            for row in r["waits"].values():
                self.assertEqual(row["count"], 32)
                self.assertEqual(row["target"], r["target"])
                self.assertEqual(row["selective"], r["selective"])
                for c, t in zip(control["seeds"], row["seeds"], strict=True):
                    self.assertEqual(c["strict"] + t["gained"] - t["lost"], t["strict"])
                    self.assertEqual(
                        t["coord"] - c["coord"],
                        row["base"] - control["base"] + t["attempts"] - c["attempts"],
                    )
