"""Missing a retraction, conditional retry and measured screen regressions."""

import unittest

from optional import lantern_latch_delay as delay
from optional import lantern_latch_loss as loss
from optional import lantern_latch_repeat as repeat


class DelayedWithdrawal(unittest.TestCase):
    def test_signal_is_late_lost_or_duplicated(self):
        self.assertEqual(delay.exposure([800, 900], [10, 20], 0, [1, 0]), 820)
        self.assertEqual(delay.exposure([800, 900], [10, 20], 0, [1, 0], 40), 70)
        self.assertEqual(delay.exposure([800, 900], [10, 20], 1000, [0, 0]), 1700)
        data = delay.report()
        self.assertEqual(delay.OUT.read_bytes(), delay.canonical(data))
        self.assertEqual(data["lower_ratio"]["max_extra_ms_no_loss"], 65)
        for key in ("no_retry", "retry_if_latest"):
            for counts in data[key]["scenarios"].values():
                self.assertEqual(sum(x["masks"] for x in counts), 64)
        self.assertFalse(data["no_retry"]["scenarios"]["0"][1]["tenfold"])

    def test_never_repeat_a_superseded_or_expired_board(self):
        msg = {"seq": 4, "totals": [["00000", "99999", 110000]]}
        wire = repeat.device.f.encode(msg)
        for stamp in (1, 139, 200):
            self.assertIsNone(repeat.repeat(wire, msg, 100, stamp, 200))
        self.assertIsNone(repeat.repeat(wire, msg | {"seq": 5}, 100, 140, 200))
        self.assertIsNone(repeat.repeat(wire, msg | {"totals": []}, 100, 140, 200))
        self.assertEqual(repeat.repeat(wire, msg, 100, 140, 200), wire)

    def test_replay_and_timing_fault(self):
        doc = loss.read()
        obs = loss.evaluate(doc)
        for cost in obs["costs"].values():
            self.assertEqual(cost["early"], 0)
            self.assertEqual(cost["changed"], 6)
            self.assertEqual(cost["unchanged"], 6)
        case = doc["records"][0]
        case["again"] = case["first"] + 1
        with self.assertRaises(ValueError):
            loss.evaluate(doc)
