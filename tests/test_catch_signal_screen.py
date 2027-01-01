"""Signal display grading is reproducible without X11, D-Bus or a user session."""

import json
from unittest import TestCase
from unittest.mock import patch

from optional import catch_signal_screen as lab

SAVED = 1_700_000_000_000
UNTIL = SAVED + 20_000


def evidence(start=500, last=3500, *, samples=None, skip=()):
    frames = []
    for time in range(-100, 5060, 10):
        if time in skip:
            continue
        label = "exact" if start <= time <= last else "blank"
        if samples and time in samples:
            label = samples[time]
        frames.append((SAVED + time, label, SAVED + time))
    trace = lab._runs(frames)
    return {
        "sends": [[SAVED + start, 5, SAVED + start + 20]],
        "trace": trace,
        **lab._summary(trace),
    }


def score(item, until=UNTIL):
    return lab.grade(json.loads(json.dumps(item)), SAVED, until)


class ScreenEvidence(TestCase):
    def test_complete_coverage_and_strict_clear(self):
        row = evidence()
        graded = score(row)
        self.assertTrue(graded["timely"])
        self.assertEqual(graded["ms"], 3000)
        self.assertEqual(graded["first_ms"], 500)
        self.assertEqual(graded["margin_ms"], 1490)
        self.assertEqual(graded["gap_ms"], 10)
        self.assertTrue(score(row, SAVED + 4131)["timely"])
        self.assertFalse(score(row, SAVED + 4130)["timely"])
        self.assertFalse(score(evidence(last=3490))["timely"])
        self.assertFalse(score(evidence(last=4990))["timely"])

    def test_expiry_is_checked_at_send_and_at_removal(self):
        self.assertFalse(score(evidence(start=1370, last=4800))["timely"])
        self.assertTrue(score(evidence(start=1360, last=4800))["timely"])
        row = evidence(last=4300)
        self.assertFalse(score(row, SAVED + 4310)["timely"])
        self.assertTrue(score(row, SAVED + 4311)["timely"])
        row["sends"][0][0] += 1
        self.assertFalse(score(row)["timely"])

    def test_unknown_breaks_continuity(self):
        row = evidence(last=4010, samples={2000: "unknown"})
        graded = score(row)
        self.assertFalse(graded["timely"])
        self.assertEqual(graded["unknown"], 1)
        self.assertEqual(graded["runs"], 1)
        self.assertEqual(graded["ms"], 2000)
        self.assertTrue(score(evidence(last=4010, samples={530: "unknown"}))["timely"])

    def test_no_duplicates_or_wrong_prices_or_unrequested_cards(self):
        bad = score(evidence(last=4020, samples={530: "wrong"}))
        self.assertEqual(bad["wrong"], 1)
        self.assertFalse(bad["timely"])
        twice = score(evidence(samples={4000: "exact"}))
        self.assertEqual(twice["runs"], 2)
        self.assertFalse(twice["timely"])
        row = evidence()
        row["sends"] = []
        self.assertFalse(score(row)["timely"])
        row["sends"] = [[SAVED + 400, i, SAVED + 401] for i in (5, 6)]
        self.assertFalse(score(row)["timely"])

    def test_no_send_all_blank(self):
        row = evidence(last=0)
        row["sends"] = []
        graded = score(row)
        self.assertTrue(graded["covered"])
        self.assertFalse(graded["timely"])
        self.assertFalse(graded["shown"])
        self.assertIsNone(graded["first_ms"])
        self.assertIsNone(graded["margin_ms"])
        self.assertEqual(graded["ms"], 0)

    def test_sparse_and_truncated_sampling(self):
        self.assertTrue(score(evidence(skip=range(2000, 2090, 10)))["covered"])
        for skip in (
            range(2000, 2100, 10),
            range(-100, 10, 10),
            [5050],
        ):
            grade = score(evidence(skip=skip))
            self.assertFalse(grade["covered"])
            self.assertFalse(grade["timely"])

    def test_capture_interval_does_not_inflate_visibility(self):
        row = evidence()
        frames = list(lab._expand(row["trace"]))
        a, b, c = frames[60]
        self.assertEqual((a, b, c), (SAVED + 500, "exact", SAVED + 500))
        frames[60] = (a, b, c + 1)
        trace = lab._runs(frames)
        self.assertEqual(list(lab._expand(trace)), frames)
        updated = row | {"trace": trace} | lab._summary(trace)
        self.assertEqual(score(updated)["ms"], 2999)
        self.assertFalse(score(updated)["timely"])

    def test_corrupted_summary_or_offsets_are_rejected(self):
        row = evidence()
        for value in (
            {"gap": 8},
            {"runs": True},
            {"first": SAVED},
            {"sends": [[SAVED, False, SAVED + 1]]},
        ):
            with self.assertRaises(ValueError):
                score(row | value)
        for segment in (
            [SAVED, "silence", [0]],
            [SAVED, "blank", [0, 1]],
            [SAVED, "blank", [-1]],
        ):
            with self.assertRaises(ValueError):
                score(row | {"trace": [segment]})
        trace = row["trace"]
        for prefix in ([trace[0]], [trace[2]]):
            with self.assertRaises(ValueError):
                score(row | {"trace": prefix + trace})


class ScreenGate(TestCase):
    def test_invalid_labels_and_sku(self):
        for labels in ([], ["a", "a"], [""], ["a", 1], list(map(str, range(65)))):
            with self.assertRaises(ValueError):
                lab.Screens(labels)
        with self.assertRaises(ValueError):
            lab.Screens(["a"], sku="OTHER")

    def test_one_transient_card_only(self):
        card = {
            "status": "local_card",
            "sku": "BOOK",
            "total": 99000,
            "currency": "KRW",
            "issued_ms": SAVED + 500,
            "start_before_ms": SAVED + 1370,
            "duration_ms": 3500,
            "remove_by_ms": SAVED + 5000,
        }
        with (
            patch.object(lab, "_show", return_value=5) as show,
            patch.object(lab, "now", return_value=SAVED + 500) as clock,
        ):
            screen = lab.Screens(["one"])
            with self.assertRaises(ValueError):
                screen.send("one", card)
            screen.active = True
            screen.busy = set()
            screen.screens = {"one": object()}
            screen.sends = {"one": []}
            for invalid in (
                {"status": "hold"},
                {"sku": "SKU0000"},
                {"total": 99001},
                {"duration_ms": 4200},
                {"currency": "USD"},
                {"remove_by_ms": SAVED + 4999},
            ):
                with self.assertRaises(ValueError):
                    screen.send("one", card | invalid)
            clock.return_value = SAVED + 1370
            self.assertIsNone(screen.send("one", card))
            show.assert_not_called()
            clock.return_value = SAVED + 600
            self.assertEqual(screen.send("one", card), 5)
            with self.assertRaises(ValueError):
                screen.send("one", card)
            show.assert_called_once()
            self.assertEqual(screen.sends["one"], [[SAVED + 600, 5, SAVED + 600]])
