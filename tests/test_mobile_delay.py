"""Cross-check the mobile latency replay against the planner and a second count."""

import json
import unittest
from itertools import product
from unittest.mock import Mock

from optional import mobile_delay as lab
from optional import mobile_trial
from optional.mobile_timing import Span


class Delay(unittest.TestCase):
    def test_latency_replay(self):
        data = json.loads(lab.PATH.read_bytes())
        lab.validate(data)
        for key, expected in [("spot_1", 163117), ("spot_5", 14877), ("fuel", 5466)]:
            for delay in ("15", "16", "60"):
                self.assertEqual(
                    sum(
                        m["by_delay"][delay]["budget"]["60"]["hits"]
                        for m in data[key].values()
                    ),
                    expected,
                )

    def test_small_exhaustive_boundaries(self):
        limit = 86400
        points = [0, limit]
        for budget in lab.DELAYS:
            for t in [
                limit // 2 - 315,
                limit - 3600 - budget,
                limit // 2 - 315 + 3600 + budget,
            ]:
                points.extend([t - 1, t, t + 1])
        windows = [Span(a, b, None) for a, b in product(points, repeat=2) if a < b]
        grid = lab.matrix(windows, limit)
        for delay in lab.DELAYS:
            for budget in lab.DELAYS:
                total = 0
                for s in windows:
                    earliest = s.start
                    latest = s.stop - delay - 3600
                    if (
                        earliest <= 42885 <= latest
                        or earliest <= 82800 - budget <= latest
                    ):
                        total += 1
                self.assertEqual(
                    grid["by_delay"][str(delay)]["budget"][str(budget)]["hits"], total
                )

    def test_just_one_second_over(self):
        span = Span(80000, 86400, None)
        for budget in lab.DELAYS:
            t = 82800 - budget
            self.assertEqual(lab.hits([span], [t], budget), {0})
            self.assertFalse(lab.hits([span], [t], budget + 1))
            self.assertFalse(lab.hits([Span(t + 1, 86400, None)], [t], budget - 1))

    def test_record_excludes_marker_and_key(self):
        raw = '<map><string name="state">posted</string><string name="key">omit</string><int name="marker" value="41"/><long name="wake" value="202"/><boolean name="free" value="true"/></map>'
        self.assertEqual(
            mobile_trial.read_state(raw), {"state": "posted", "wake": 202, "free": True}
        )
        device = Mock()
        device.shell.return_value = "235.17 14.82"
        self.assertEqual(mobile_trial.clock(device), 235170)
        self.assertEqual(mobile_trial.tap(639, 479), "input tap 639 479")
        with self.assertRaises(ValueError):
            mobile_trial.tap(-1, 0)
        with self.assertRaises(ValueError):
            mobile_trial.snapshot(device, "../private")


if __name__ == "__main__":
    unittest.main()
