"""Check delayed candidate identity against independent per-minute observations."""

from copy import deepcopy
from itertools import pairwise, product
from unittest import TestCase

from optional import catch_share_interval as s


class IntervalCase(TestCase):
    def test_post_needs_left_state_and_ignores_future(self):
        rows = [(0, 130), (120, 110), (165, 90), (181, 200)]
        self.assertEqual(s.post(rows, 180), (90, {15: 90, 60: 110, 180: 130}))
        self.assertEqual(s.post(rows, 181), (200, {15: 200, 60: 200, 180: 200}))
        with self.assertRaises(ValueError):
            s.post(rows[1:], 180)

    def test_first_can_be_both_old_and_still_eligible(self):
        x = [(177240, 1599), (178575, 1559)]
        y = x + [(178690, 1599), (178710, 1559)]
        first = s.post(x, 178680)
        a = s.post(x, 178740)
        b = s.post(y, 178740)
        self.assertEqual((a[0], a[1][180]), (b[0], b[1][180]))
        self.assertEqual(a[1][60], 1559)
        self.assertEqual(b[1][60], 1599)
        self.assertEqual(s.decide(a, 1579, 60), "quiet")
        self.assertEqual(s.decide(b, 1579, 60), "review")
        self.assertIn("changed_fn", s.score(y, 178680, 60, first, b, 1579))

    def test_direct_clock_and_active_entry(self):
        comparisons = 0
        for lag in s.WAITS:
            end = 180 + lag
            anchors = sorted({0, 1, 179, 180, 181, 182, end - 60, end - 15, end})
            for values in product((1, 3), repeat=len(anchors)):
                # At minute 179 the prior value is outside the limit. The value
                # at the first check must be inside it.
                if values[anchors.index(179)] != 3 or values[anchors.index(180)] != 1:
                    continue
                rows = list(zip(anchors, values, strict=True))
                per_minute = []
                for (a, v), (b, _) in pairwise(rows):
                    per_minute.extend([v] * (b - a))
                per_minute.append(rows[-1][1])
                first = s.post(rows, 180)
                second = s.post(rows, end)
                self.assertEqual(
                    second[1], {w: max(per_minute[-1 - w :]) for w in s.WINDOWS}
                )
                flags = s.score(rows, 180, lag, first, second, 2)
                fresh = per_minute[-1] <= 2 and 3 in per_minute[180:]
                self.assertEqual("new" in flags, fresh)
                action = s.decide(second, 2, lag)
                if action != "history":
                    self.assertEqual(action == "review", fresh)
                if lag in (15, 16, 60, 61):
                    self.assertNotEqual(action, "history")
                comparisons += 1
        self.assertGreater(comparisons, 700)

    def test_identical_short_windows_need_history(self):
        a = [(0, 110), (180, 90)]
        b = a + [(181, 110), (182, 90)]
        for width in (15, 60):
            for lag in (width, width + 1):
                self.assertEqual(s.decide(s.post(a, 180 + lag), 100, lag), "quiet")
                self.assertEqual(s.decide(s.post(b, 180 + lag), 100, lag), "review")
            for lag in (width - 1, width + 2):
                one = s.post(a, 180 + lag)
                two = s.post(b, 180 + lag)
                self.assertEqual(one, two)
                self.assertEqual(s.decide(one, 100, lag), "history")

    def test_whole_minutes_matter(self):
        # At second zero an old alert has just been handled. A new price above
        # the cap held for only ten seconds before the first minute ended.
        for width in (15, 60):
            gap = (width + 1) * 60
            timeline = [90] * (gap + 1)
            timeline[10:20] = [110] * 10
            self.assertEqual(max(timeline), 110)
            self.assertEqual(max(timeline[-width * 60 - 1 :]), 90)

    def test_lag_limits_and_missing_prices(self):
        packet = (100, {15: 100, 60: 200, 180: 200})
        for lag in (0, 181, True, 1.2):
            with self.assertRaises(ValueError):
                s.decide(packet, 100, lag)
        for high in (
            {15: 100, 180: 100},
            {15: 80, 60: 100, 180: 100},
            {15: 100, 60: 130, 180: 120},
        ):
            with self.assertRaises(ValueError):
                s.decide((100, high), 100, 15)
        x = [(0, 110), (180, 90)]
        rows = x + [(241, None), (249, 93)]
        times = [t for t, _ in rows]
        self.assertEqual(s.extend(x, rows, times, 180, 60), x)
        self.assertIsNone(s.extend(x, rows, times, 180, 61))
        self.assertIsNone(s.extend(x, rows, times, 180, 90))

    def test_integer_cap_sweep(self):
        x = [
            (0, 150),
            (100, 140),
            (180, 90),
            (193, 98),
            (201, 91),
            (202, 99),
            (230, 121),
        ]
        first = s.post(x, 180)
        second = s.post(x, 210)
        bands = s.caps(x, 210, first)
        self.assertEqual(bands, [90, 91, 98, 99, 140])
        for cap in range(90, 150):
            representative = max(k for k in bands if k <= cap)
            self.assertEqual(
                s.score(x, 180, 30, first, second, cap),
                s.score(x, 180, 30, first, second, representative),
            )

    def test_audit_rejects_changed_counts_and_inputs(self):
        snapshot = s.read()
        for tag in ("source", "simulation", "data"):
            altered = deepcopy(snapshot)
            if tag == "source":
                altered["sources"]["panel"] = "changed"
            elif tag == "simulation":
                altered["simulations"]["16"]["m15_fn"] += 1
            else:
                altered["groups"]["60"]["20"]["nearest_fp"] += 1
            with self.assertRaises(ValueError):
                s.audit(altered)

    def test_published_table_matches_original_replay(self):
        report = (s.c.ROOT / "research/catch-share-interval.ko.md").read_text(
            encoding="utf-8"
        )
        actual = []
        for line in report.splitlines():
            if line.startswith("| ") and line[2].isdigit():
                actual.append(
                    [int(cell.replace(",", "")) for cell in line.split("|")[1:-1]]
                )
        data = s.read()
        expected = []
        for lag in s.WAITS:
            x = data["groups"][str(lag)]["20"]
            expected.append(
                [
                    lag,
                    x["both"],
                    x["new"],
                    15 if lag <= 37 else 60,
                    x["nearest_fp"],
                    x["nearest_fn"],
                    x["need_new"] + x["need_old"],
                    x["need_new"],
                ]
            )
        self.assertEqual(actual, expected)
        self.assertEqual(
            sum(row["first"] for row in data["simulations"].values()), 2214
        )

    def test_first_minute_can_reverse_the_decision(self):
        price = [(112440, 2059), (113880, 1999)]
        t = 113880
        first = s.post(price, t)
        self.assertIn(
            "nearest_fp", s.score(price, t, 59, first, s.post(price, t + 59), 2039)
        )
        self.assertNotIn(
            "nearest_fp", s.score(price, t, 60, first, s.post(price, t + 60), 2039)
        )
        self.assertEqual(s.decide(s.post(price, t + 59), 2039, 59), "history")
        self.assertEqual(s.decide(s.post(price, t + 60), 2039, 60), "quiet")
