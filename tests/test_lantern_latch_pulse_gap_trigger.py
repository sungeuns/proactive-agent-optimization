"""Independent tests of budgeted, delayed once-daily triggers."""

import unittest
from copy import deepcopy
from itertools import product

from optional import lantern_latch_pulse_gap_trigger as study

D, W = 86400, 604800


def station(opening, *changes):
    return (
        [
            study.base.ENROLL,
            study.base.START,
            *(study.base.START + t for t, _ in changes),
        ],
        [120, opening, *(price for _, price in changes)],
    )


def arm():
    return dict.fromkeys(study.FIELDS, 0)


class Trigger(unittest.TestCase):
    def test_wire_has_both_totals_and_never_uses_a_personal_limit(self):
        stations = [station(110, (8, 105), (12, 120), (20, 100)), station(99, (8, 90))]
        raw = list(study.messages(stations, 0))
        self.assertEqual([len(b) for b in raw], [16] * 3)
        self.assertEqual(raw[0], bytes.fromhex("0000 00000008 000000006e 0000000069"))
        self.assertEqual(
            [study.receive(b, [100, 100]) for b in raw],
            [(8, False), (8, False), (20, True)],
        )
        self.assertEqual(study.receive(raw[0], [105, 100]), (8, True))
        self.assertEqual(study.receive(raw[0], [110, 100]), (8, False))
        for payload in (raw[0][1:], raw[0] + b"!", raw[1], bytes(16)):
            with self.assertRaises(ValueError):
                study.receive(payload, [100])

    def test_first_trigger_ties_fallback_and_sunday_cutoff(self):
        stream = [
            (1, False),
            (5, True),
            (5, True),
            (20, True),
            (2 * D - 1, True),
            (W, True),
        ]
        a = arm()
        ticks = study.schedule(a, stream, 4, 0, False)
        self.assertEqual(
            ticks, (5, 2 * D - 1, 3 * D - 1, 4 * D - 1, 5 * D - 1, 6 * D - 1, W - 1, W)
        )
        self.assertEqual(
            (a["sent"], a["late_signals"], a["triggered"], a["fallback"]), (6, 1, 2, 5)
        )

    def test_delay_crosses_midnight_and_outage_applies_at_receipt(self):
        stream = [
            (D - 600, True),
            (2 * D - 600, True),
            (3 * D - 1, True),
            (W - 600, True),
        ]
        a = arm()
        ticks = study.schedule(a, stream, 0, 600, True)
        self.assertEqual(ticks[:4], (D - 1, D, 3 * D - 1, 3 * D + 599))
        self.assertEqual(a["received"], 2)
        self.assertEqual(a["triggered"], 2)
        no_loss = arm()
        study.schedule(no_loss, stream, 0, 600, False)
        self.assertEqual(no_loss["late_signals"], 1)
        self.assertEqual(no_loss["triggered"], 3)

    def test_exhaustive_small_schedules_match_first_arrival_per_day(self):
        stamps = (1, 2, D - 3600, D, 2 * D - 1, 2 * D, W - 1, W)
        for flags in product((False, True), repeat=len(stamps)):
            signals = list(zip(stamps, flags, strict=True))
            for delay, outage in study.MODES.values():
                candidate = study.schedule(arm(), signals, 4, delay, outage)
                expectation = []
                for day in range(7):
                    times = [
                        t + delay
                        for t, yes in signals
                        if yes
                        and day * D <= t + delay < (day + 1) * D
                        and not (outage and (28 + day) % 5 == 2)
                    ]
                    expectation.append(min(times, default=(day + 1) * D - 1))
                self.assertEqual(candidate, (*expectation, W))

    def test_stale_trigger_spends_slot_even_when_it_misses_later_offer(self):
        events = [(1, 10), (1000, 3000)]
        a = arm()
        checks = study.schedule(a, [(1, True), (1000, True)], 4, 600, False)
        study.score(a, events, checks)
        self.assertEqual((a["found"], a["requests"]), (0, 8))
        checks = study.schedule(arm(), [(1, True), (1000, True)], 4, 1200, False)
        b = arm()
        study.score(b, events, checks)
        self.assertEqual(b["found"], 1)

    def test_exclusive_end_inclusive_three_hours_and_close_deduplication(self):
        a = arm()
        study.score(
            a, [(1, 10801), (1, 10802), (W - 10801, W + 1), (W, W + 1)], (10801, W)
        )
        self.assertEqual((a["found"], a["within3h"], a["ended3h"]), (3, 2, 1))

    def test_six_and_two_year_samples_keep_late_and_missed_separate(self):
        doc = study.read()
        for years, entries, hourly, expected, irrelevant in (
            (study.MAIN, 22486, 22398, (13608, 7807, 1071), 284011),
            (study.EXTRA, 2705, 2684, (1905, 656, 144), 30728),
        ):
            totals = study.totals(doc, years)
            self.assertEqual(totals["episodes"], entries)
            arms = totals["arms"]
            self.assertEqual(arms["hourly"]["within3h"], hourly)
            self.assertEqual(
                tuple(arms["now"][key] for key in ("within3h", "late", "missed")),
                expected,
            )
            self.assertEqual(arms["now"]["irrelevant"], irrelevant)
            self.assertEqual(arms["now"]["sent_bytes"], (entries + irrelevant) * 16)
            for name, a in arms.items():
                self.assertEqual(a["within3h"] + a["late"] + a["missed"], entries)
                self.assertEqual(a["within3h"] + a["late_or_missed"], entries)
                self.assertEqual(a["sent"], a["lost"] + a["received"])
                self.assertEqual(
                    a["requests"], totals["weeks"] * (169 if name == "hourly" else 8)
                )
                if name in study.MODES:
                    self.assertEqual(
                        a["triggered"] + a["fallback"], totals["weeks"] * 7
                    )
            self.assertLess(arms["now"]["within3h"] * 100, hourly * 95)
            for fixed in ("fixed", "public"):
                self.assertGreater(
                    10 * arms["now"]["late_or_missed"], arms[fixed]["late_or_missed"]
                )

    def test_reject_counter_and_trigger_budget_tampering(self):
        doc = study.read()
        for policy, key in (
            ("public", "within3h"),
            ("fixed", "sent"),
            ("hourly", "requests"),
            ("now", "sent"),
            ("m10", "received"),
            ("h6_lost", "triggered"),
        ):
            bad = deepcopy(doc)
            bad["panels"]["2021"]["arms"][policy][key] += 1
            with self.subTest(policy=policy, key=key), self.assertRaises(ValueError):
                study.check(bad)
