"""Field replay controls without reading any original seller records."""

import unittest
from unittest.mock import patch

from optional import lantern_latch_pulse_tail_field as field


def store(*series):
    return [*series, *([(100,) * 25] * (10 - len(series)))]


def replay(block, index=0):
    results = {
        sample: {k: field.blank() for k in field.SCHEDULES} for sample in field.SAMPLES
    }
    field.score(results, index, block)
    return results


class TailFieldTest(unittest.TestCase):
    def test_roundtrip_rewind_including_rises_and_quiet_ticks(self):
        rows = [
            (100,) * 10,
            (101,) * 10,
            (101,) * 10,
            (90, 101) + (30000,) * 8,
            (130,) * 10,
        ]
        body = field.rewind(6, rows)
        self.assertEqual(field.restore(6, body), rows)
        self.assertEqual(len(field.rewind(6, [rows[0]] * 5)), 16)
        for bad in (body[:-1], body + b"\x00", b"X" + body[1:]):
            with self.assertRaises(ValueError):
                field.restore(6, bad)
        with self.assertRaises(ValueError):
            field.restore(7, body)

    def test_ended_and_reentered_after_registration(self):
        # Registered already in budget. Reentry at 8 remains visible at 9.
        # Another brief spell at 11 ends before the next opportunity.
        row = [100] * 4 + [90, 90, 100, 95, 95, 100, 95] + [100] * 14
        result = replay(store(row))["all"]["every4"]
        self.assertEqual(
            (result["episodes"], result["ceiling"], result["vanished"]), (2, 1, 1)
        )
        for name in ("current", "direct"):
            self.assertEqual(result["arms"][name]["avoidable"], 1)
        for name in ("tail2", "tail4", "rewind4"):
            arm = result["arms"][name]
            self.assertEqual((arm["found"], arm["exact"], arm["missed"]), (1, 1, 1))
        self.assertEqual(result["arms"]["direct"]["received"], 0)

    def test_eligibility_and_exact_start_are_distinct(self):
        block = store([100] * 5 + [95] * 20, [100] * 8 + [90] * 17)
        checks = replay(block, 11)
        four = checks["all"]["every4"]["arms"]
        current = four["current"]
        self.assertEqual((current["found"], current["exact"]), (2, 0))
        self.assertEqual((current["guessed_correct"], current["guessed_wrong"]), (1, 1))
        self.assertEqual(four["tail4"]["exact"], 2)
        self.assertEqual(four["tail2"]["exact"], 1)
        self.assertEqual(four["direct"]["exact"], 1)
        self.assertEqual(checks["all"]["every5"]["arms"]["tail4"]["avoidable"], 1)
        self.assertEqual(checks["all"]["every"]["arms"]["current"]["exact"], 2)
        single = checks["single"]["every4"]["arms"]
        self.assertEqual(single["current"]["guessed_correct"], 1)
        self.assertEqual(single["current"]["guessed_wrong"], 0)
        for arm, row in four.items():
            for key in ("messages", "received", "bytes", "with64"):
                self.assertEqual(row[key], single[arm][key])

    def test_missing_last_and_closed_are_separate(self):
        row = [100] * 14 + [95] + [100] * 9 + [95]
        result = replay(store(row))["all"]["lost10"]
        self.assertEqual(
            (result["vanished"], result["no_arrival"], result["ceiling"]), (1, 1, 0)
        )
        direct = result["arms"]["direct"]
        self.assertEqual((direct["messages"], direct["received"]), (2, 0))
        self.assertEqual(direct["with64"], direct["bytes"] + 128)
        self.assertEqual(result["arms"]["tail20"]["missed"], 2)

    def test_empty_frames_do_not_move_anchor(self):
        block = store([100] * 12 + [90] * 13)
        frames = field.publish(block)["tail4"]
        caps = field.single.limits("all", 0, block)
        with patch.object(field.tail, "match", wraps=field.tail.match) as matcher:
            received, detected = field.detect(
                "tail4", frames, (9, 13, 17, 21, 25), (100,) * 10, caps
            )
        self.assertEqual(received, 1)
        self.assertEqual(detected, [(0, 13, 13, 90)])
        matcher.assert_called_once_with(13, 4, caps, frames[13][16:], 5)

    def test_pinned_months_and_totals_need_no_raw_files(self):
        with patch.object(field.field.d, "daily", side_effect=AssertionError):
            doc = field.read()
        self.assertEqual(
            field.verdict(doc),
            {"baseline": 6944, "missed": 4848, "ten": False, "hundred": False},
        )
        data = field.totals(doc)
        self.assertEqual(
            (data["groups"], data["episodes"], data["ceiling"]), (3658, 20987, 16139)
        )
        self.assertEqual(data["arms"]["tail4"]["avoidable"], 0)
        self.assertEqual(field.totals(doc, "single")["episodes"], 2021)
        self.assertEqual(field.totals(doc, schedule="lost10")["no_arrival"], 904)
        doc["panels"]["aug25"]["results"]["all"]["every4"]["arms"]["tail4"][
            "duplicates"
        ] = 1
        with self.assertRaises(ValueError):
            field.check(doc)
