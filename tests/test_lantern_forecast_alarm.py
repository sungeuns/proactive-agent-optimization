"""Check early notifications and recovery from misread announced prices."""

import re
import unittest
from copy import deepcopy

from optional import lantern_forecast_alarm as study


class Alarm(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = study.load()

    def test_paired_schedules(self):
        rows = self.doc["rows"]
        self.assertEqual(len(rows), 48)
        self.assertEqual(sum(map(len, rows)), 360)
        for (mode, amount, extra), events in zip(self.doc["cases"], rows, strict=True):
            times = [t for t, _, _, sent, _, _, _ in events if sent]
            if amount == 9501:
                expected = []
            elif mode == "offer_regular":
                expected = [120]
            elif mode == "offer_sale" and not extra:
                expected = [-1]
            elif mode in ("offer_sale", "announce_only"):
                expected = [-1, 120]
            else:
                expected = [0, 120]
            self.assertEqual(times, expected)
            self.assertEqual(times, [x[-2] for x in events if x[-2] is not None])
            self.assertEqual(events[-1][4], len(times))
            self.assertEqual(
                [a[0] for a in events], [t for t in study.TICKS if t != 90 or extra]
            )

    def test_shared_prices(self):
        for t in study.TICKS:
            for p in (9000, 9500, 9501):
                pages = {m: study.render(m, p, t) for m in study.NAMES}
                self.assertEqual(pages["css"], pages["offer_sale"])
                visible = {
                    re.sub("<[^>]*>", "", page.split("<body>")[1])
                    for page in pages.values()
                }
                self.assertEqual(len(visible), 1)
                self.assertEqual(
                    pages["announce_only"],
                    pages["offer_sale" if t == -1 else "current"],
                )

    def test_totals(self):
        totals = study.check(self.doc)
        for mode in ("current", "css", "offer_current", "time", "hint"):
            self.assertEqual(
                totals[mode],
                {"early": 0, "active": 4, "ended": 0, "next": 4, "over": 0},
            )
        self.assertEqual(
            totals["offer_sale"],
            {"early": 4, "active": 0, "ended": 0, "next": 2, "over": 0},
        )
        self.assertEqual(
            totals["announce_only"],
            {"early": 4, "active": 0, "ended": 0, "next": 4, "over": 0},
        )

    def test_reject_drift(self):
        for column, value in enumerate(
            [4, ["unexpected"], 10001, False, 55, 100, None]
        ):
            altered = deepcopy(self.doc)
            altered["rows"][0][2][column] = value
            with self.assertRaises(ValueError):
                study.check(altered)
