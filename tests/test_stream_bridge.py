import json
import unittest

from optional import stream_bridge as b


class StreamBridge(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(b.REPORT.read_bytes())

    def test_five_single_publishes_to_individual_clients(self):
        self.assertEqual(self.data, b.report(self.data["capture"]))
        summary = self.data["summary"]
        for mode, count in zip(
            b.MODES, (20, 0, 40, 100, 60, 80, 100, 100), strict=True
        ):
            row = summary[mode]
            self.assertEqual(row["second"], count)
            self.assertEqual(row["timely"], min(count, 40))
            self.assertEqual(row["messages"], sum(row["per_revision"]))
        self.assertEqual(summary["shared"]["per_revision"], [1] * 5)
        self.assertEqual(summary["session"]["resumed"], 80)
        self.assertEqual(summary["latest"]["retained"], 80)
        self.assertEqual(summary["latest"]["duplicate_if_each"], 140)

    def test_equal_cost_different_history(self):
        rows = self.data["summary"]
        self.assertEqual(
            len({rows[k]["mqtt_bytes"] for k in ("pair", "change", "peak")}), 1
        )
        self.assertEqual(rows["latest"]["restart_price"], 100)
        self.assertEqual(rows["latest"]["second"], 40)
        self.assertEqual(b.revisions("change", 5), [4, 5])
        self.assertEqual(b.revisions("peak", 5), [2, 5])

    def test_high_observation_outside_window_and_expired_prices(self):
        rows = [[1, 1, 0], [5, 5, 1]]
        self.assertTrue(b.classify("peak", rows)["second"])
        self.assertFalse(b.classify("peak", rows)["timely"])
        self.assertFalse(b.classify("peak", rows, cap=103000)["second"])
        later = [[1, 1, 0], [6, 6, 1]]
        for mode in ("peak", "four"):
            self.assertFalse(b.classify(mode, later, (*b.AMOUNTS, 99999))["second"])
        self.assertFalse(
            b.classify("session", [[1, 1, 0], [5, 2, 0], [5, 3, 0]])["second"]
        )

    def test_reject_false_session_and_wrong_retained_flag(self):
        arm = self.data["capture"]["arms"]["latest"]
        arm["devices"][80]["rx"][1][2] = 0
        with self.assertRaises(ValueError):
            b.grade("latest", arm)
        arm = self.data["capture"]["arms"]["session"]
        arm["devices"][60]["wire"][1][2] = 0
        with self.assertRaises(ValueError):
            b.grade("session", arm)
