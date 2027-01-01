import random
import unittest

from optional import catch_clock_wire_delay as d


class DelayedReviewTests(unittest.TestCase):
    def test_early_check_needs_consent_and_strict_enough_time(self):
        self.assertEqual(d.schedule(200, 81, 60, True), 60)
        self.assertEqual(d.schedule(200, 80, 60, True), 5)
        self.assertEqual(d.schedule(200, 80, 60, False), -1)
        self.assertEqual(d.schedule(200, 25, 60, True), -1)
        self.assertEqual(d.schedule(200, 26, 60, True), 5)
        self.assertEqual(d.schedule(200, 26, 5, True), 5)
        self.assertEqual(d.schedule(200, 21, 1, True), -1)
        for invalid in (
            (200, 20, 1, True),
            (200, 201, 60, False),
            (200, 80, 99, True),
            (200, 80, -1, False),
            (200, 80, 60, 1),
            (200, 80, True, True),
        ):
            with self.assertRaises(ValueError):
                d.schedule(*invalid)

    def test_deeper_drop_does_not_reset_entry_time(self):
        sample = d.values(
            [(0, 120), (60, 115), (180, 105)], 115, 200, 60, 105, 320, 180
        )[-1]
        self.assertEqual(
            dict(zip(d.KEYS, sample, strict=True)),
            {
                "expired": 1,
                "unknown": 0,
                "ended": 0,
                "changed": 0,
                "same": 0,
                "last_held": 0,
                "last_early": 0,
                "last_saved": 0,
                "last_invalid": 0,
                "last_unknown": 0,
                "entry_early": 1,
                "entry_saved": 1,
                "entry_invalid": 0,
                "entry_unknown": 0,
            },
        )

    def test_recent_change_can_make_an_early_review_too_late(self):
        x = d.values([(0, 120), (21, 115), (60, 105)], 115, 200, 21, 105, 320, 60)[-1]
        self.assertEqual(x[6:14], [1, 0, 1, 0, 0, 0, 0, 0])

    def test_return_after_a_rise_is_not_the_same_event(self):
        h = [(0, 120), (160, 115), (201, 120), (202, 115)]
        self.assertEqual(d.classify(h, 115, 200, 160, 115, 321, 5), "ended")
        self.assertEqual(d.classify(h, 115, 200, 160, 115, 201, 5), "unknown")
        self.assertEqual(
            d.classify(h + [(203, 113)], 115, 202, 202, 115, 321, 1), "changed"
        )
        self.assertEqual(d.classify(h, 115, 202, 202, 115, 321, 5), "same")

    def test_independent_minute_by_minute_expansion(self):
        rng = random.Random(44)
        for _ in range(25):
            h = [(0, 130)]
            for minute in range(1230, 1561):
                if rng.randrange(16) == 0:
                    amount = rng.randint(95, 140)
                    if amount != h[-1][1]:
                        h.append((minute, amount))
            prices = [next(v for at, v in reversed(h) if at <= m) for m in range(1561)]
            expected = {}
            for cut in d.CUTS:
                cap = prices[0] - cut
                entered = None
                at_change = 0
                previous = 0
                for m in range(1, 1501):
                    if prices[m] != prices[m - 1]:
                        at_change = m
                    if prices[m] > cap:
                        entered = None
                    elif prices[m - 1] > cap:
                        entered = m
                    if m - 1440 not in d.days.VISITS:
                        continue
                    if entered is not None and entered > max(m - 180, previous):
                        line = []

                        def status(
                            delay, now=m, ceiling=cap, entry=entered, prices=prices
                        ):
                            if now + delay >= entry + 180:
                                return "expired"
                            if max(prices[now : now + delay + 1]) > ceiling:
                                return "ended"
                            return (
                                "same"
                                if prices[now + delay] == prices[now]
                                else "changed"
                            )

                        for lag in d.days.LAGS:
                            reason = status(lag)
                            row = [int(reason == key) for key in d.KEYS[:5]]
                            row.append(int(m + lag - at_change >= 180))
                            for stamp in (at_change, entered):
                                moved = m + 5 < stamp + 180 <= m + lag
                                rescued = moved and status(5) == "same"
                                row.extend(
                                    [
                                        int(moved),
                                        int(rescued),
                                        int(moved and not rescued),
                                        0,
                                    ]
                                )
                            line.append(row)
                        expected[m - 1440, cut] = line
                    previous = m
            self.assertEqual(
                {(m, c): r for m, c, r in d.events(h, 1440, 1561)}, expected
            )

    def test_published_non_panel_counts(self):
        payload = d.read()
        overall = d.zero()
        for sections in payload["groups"].values():
            d.add(overall, sections["other"])
        self.assertEqual(
            overall[-1],
            [
                57194,
                4,
                462,
                2154,
                134734,
                54950,
                50219,
                50099,
                120,
                0,
                52315,
                52208,
                107,
                0,
            ],
        )
        payload["groups"]["Diesel"]["month7"][2][1] += 1
        with self.assertRaises(ValueError):
            d.audit(payload)
