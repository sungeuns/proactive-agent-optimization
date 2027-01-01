import unittest
from unittest.mock import patch

from optional import lantern_latch_pulse_pace_calendar as calendar


def stream(day, *hits):
    return day, [
        (day + i, 9 if score is not None else 0, score or 0)
        for i, score in enumerate(hits, 1)
    ]


class CalendarTest(unittest.TestCase):
    def test_no_future_credit_and_same_day_registration(self):
        busy = stream(5, 1, 1, 1, 1, 1, 1, 1)
        when, _ = calendar.calendar_schedule([busy, stream(11)], "global")
        # Day 10 is blocked. The day 11 join funds that day’s read.
        self.assertEqual(when, [[6, 7, 8, 9, 11, 12], []])
        earlier, _ = calendar.calendar_schedule([busy], "global")
        self.assertEqual(earlier, [[6, 7, 8, 9]])
        self.assertEqual([t for t in when[0] if t < 11], earlier[0])

    def test_calendar_order_and_bank_boundaries(self):
        busy = stream(6, 1, 1, 1, 1, 1, 1)
        streams = [busy, *([stream(5)] * 32)]
        when, _ = calendar.calendar_schedule(streams, "calendar32")
        self.assertEqual(when[0], [6, 7, 8, 9])
        for mode in ("calendar128", "global"):
            when, _ = calendar.calendar_schedule(streams, mode)
            self.assertEqual(when[0], [6, 7, 8, 9, 10, 11])
        after, _ = calendar.calendar_schedule(
            [busy, *([stream(5)] * 128)], "calendar128"
        )
        self.assertEqual(after[0], [6, 7, 8, 9])

    def test_priority_hits_usage_then_registration(self):
        a = stream(5, 1, 1, 1, 1, 1)
        b = stream(5, None, 1, 1, 1, 1)
        when, _ = calendar.calendar_schedule([a, b], "global")
        self.assertEqual(when, [[6, 7, 8, 9], [7, 8, 9, 10]])
        more = stream(5, 1, 1, 1, 1, 2)
        when, _ = calendar.calendar_schedule([more, b], "global")
        self.assertEqual(when, [[6, 7, 8, 9, 10], [7, 8, 9]])
        # Three catalogs spend 10 tickets, then compete for the last two.
        c = stream(5, None, None, 1, 1, 1)
        when, _ = calendar.calendar_schedule([a, a, c], "global")
        self.assertEqual([10 in visits for visits in when], [True, False, True])

    def test_lag_uses_next_observation_and_retry_is_deduplicated(self):
        when, _ = calendar.calendar_schedule([(5, [(6, 9, 1), (16, 0, 0)])], "late")
        self.assertEqual(when, [[7]])
        # The tenth non-empty body follows a quiet observation and nine nonmatches.
        row = stream(5, None, *([0] * 9), 1, 1)
        for name, visits, copies, dropped in (
            ("global", [16, 17], 1, 0),
            ("lost", [17], 1, 1),
            ("retry", [16, 17], 2, 1),
            ("correlated", [17], 2, 2),
        ):
            when, counts = calendar.calendar_schedule([row], name)
            self.assertEqual(when, [visits])
            self.assertEqual(counts[0]["signals"], 11 * copies)
            self.assertEqual(counts[0]["hint_bytes"], 99 * copies)
            self.assertEqual(counts[0]["discarded"], dropped)

    def test_matched_controls_raw_free(self):
        with patch.object(calendar.field.field.d, "daily", side_effect=AssertionError):
            doc = calendar.read()
            prior = calendar.field.read()
        for name in ("mar", "may"):
            prev = prior["panels"][name]["results"]["all"]
            panel = doc["panels"][name]
            self.assertEqual(panel["episodes"], prev["episodes"])
            for arm in calendar.CONTROLS:
                self.assertEqual(
                    {key: panel["arms"][arm][key] for key in calendar.field.METRICS},
                    prev["arms"][arm],
                )
        totals = calendar.totals(doc)
        self.assertEqual((totals["groups"], totals["episodes"]), (4594, 23679))
        for arm in ("periodic", "trained", "range"):
            self.assertEqual(totals["arms"][arm]["reads"], 4 * totals["groups"])
        self.assertEqual(
            calendar.verdict(doc),
            {"baseline": 6082, "missed": 1175, "ten": False, "hundred": False},
        )
        doc["panels"]["mar"]["arms"]["range"]["early"] -= 1
        with self.assertRaises(ValueError):
            calendar.check(doc)
