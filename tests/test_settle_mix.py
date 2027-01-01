"""Virtual merchant and device comparison, fully offline."""

import json
import unittest
from unittest.mock import patch

from optional import settle_mix as m


class TestMix(unittest.TestCase):
    def test_stored_rows_against_independent_arithmetic(self):
        data = json.loads(m.OUT.read_bytes())
        summary = m.verify(data)
        self.assertEqual(len(data["profiles"]), 32)
        self.assertEqual(len(data["rows"]), 57)
        for group, eligible in (("first", 352), ("extra", 1440)):
            for row in summary[group]["arms"].values():
                self.assertEqual(row["eligible"], eligible)
                self.assertEqual(
                    sum(row[k] for k in ("hit", "miss", "wrong", "later", "silent")),
                    384 if group == "first" else 1440,
                )
        self.assertEqual(summary["extra"]["arms"]["guard"]["after_close"], 113)
        self.assertEqual(summary["first"]["arms"]["slack"]["hit"], 352)
        self.assertEqual(summary["extra"]["arms"]["slack+guard"]["room_error"], 0)
        data["rows"]["steady"]["pace+guard"][0][2] += 1
        with self.assertRaises(ValueError):
            m.verify(data)

    def test_actual_clients_replay_including_erased_marker(self):
        data = json.loads(m.OUT.read_bytes())
        with (
            patch("socket.socket", side_effect=AssertionError),
            patch("socket.getaddrinfo", side_effect=AssertionError),
        ):
            for c in m.FIRST + (m.CASES[-1],):
                for mode in m.MODES:
                    with self.subTest(case=c.name, mode=mode):
                        self.assertEqual(
                            m.trial(c, mode, data["profiles"][1]),
                            data["rows"][c.name][mode][1],
                        )

    def test_wait_overlaps_instead_of_adding(self):
        profile = [200, 50, 100, 55, 55, 165]
        early = m.Case("early", 450, 750)
        later = m.Case("later", 1000, 1300)
        self.assertEqual(m.trial(early, "guard", profile)[2], 750)
        self.assertEqual(m.trial(early, "pace+guard", profile)[2], 950)
        self.assertEqual(m.trial(later, "pace+guard", profile)[2], 1300)
        self.assertEqual(m.trial(later, "slack+guard", profile)[2], 1350)

    def test_short_window_and_guard_after_close(self):
        p = [200, 50, 100, 55, 55, 165]
        tiny = m.Case("tiny", 1000, 1300, width=600)
        self.assertEqual(m.trial(tiny, "fixed", p)[1:3], [2, -1])
        observed = m.trial(tiny, "pace+guard", p)
        self.assertEqual(observed, [1100, 5, 1300, 1675, 0, "not-ready"])
        for width, expected in ((1199, 350), (1200, 950)):
            c = m.Case("lost", 1250, 1550, width=width, signal="lost")
            r = m.trial(c, "pace+guard", p)
            self.assertEqual(r[2], expected)
            self.assertEqual(m.classify(c, r), "later")

    def test_early_publication_does_not_hide_runtime_receipt_rejection(self):
        p = [200, 50, 100, 55, 55, 165]
        c = m.Case("late", 850, 1150, signal="late")
        self.assertEqual(m.trial(c, "guard", p)[-1], "rejected")
        self.assertEqual(m.trial(c, "plain", p)[4], 10)
        self.assertEqual(m.trial(c, "slack+guard", p)[4], 11)

    def test_exact_handoff_cutoff_and_stale_classification(self):
        p = [200, 50, 100, 55, 55, 165]
        for duration, sku in ((375, 0), (376, 10)):
            self.assertEqual(
                m.trial(m.Case("short", width=duration, after=m.d.FREE), "plain", p)[4],
                sku,
            )
        for when, grade in ((450, "wrong"), (850, "later")):
            case = m.Case("lost", when, 0, signal="lost")
            self.assertEqual(m.classify(case, m.trial(case, "guard", p)), grade)
