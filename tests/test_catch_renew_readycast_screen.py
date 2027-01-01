"""Offline replay only. Native capture is always an explicit separate operation."""

import json
import unittest
from unittest.mock import patch

from optional import catch_renew_readycast_screen as check
from optional import catch_renew_readycast_screen_capture as capture


class SampleTests(unittest.TestCase):
    def setUp(self):
        self.samples = [[t, t + 300, "A"] for t in range(1000, 521001, 10000)]

    def test_boundary_and_time_under_observation(self):
        r = check.exposure(self.samples, "A", 511000, 800)
        self.assertEqual(r["first"], 1000)
        self.assertEqual(r["run"], 499700)
        self.assertEqual([r["late"], r["over"]], [2, 10000])
        self.assertGreater(
            check.exposure(self.samples, "A", 511301, 800)["run"], 500000
        )

    def test_small_gap_price_or_content_change(self):
        for label in ["unknown", "wrongA", "BC", "blank", "busy"]:
            with self.subTest(label=label):
                self.samples[28][-1] = label
                self.assertLess(
                    check.exposure(self.samples, "A", 600000, 800)["run"], 300000
                )
        self.samples[28][-1] = "ABC"
        self.assertGreater(
            check.exposure(self.samples, "A", 600000, 800)["run"], 500000
        )

    def test_big_gap_and_unissued_row(self):
        samples = self.samples[:23] + self.samples[32:]
        self.assertLess(check.exposure(samples, "A", 600000, 800)["run"], 300000)
        with self.assertRaisesRegex(ValueError, "unsubmitted"):
            check.exposure(samples, "A", 600000, None)
        with self.assertRaisesRegex(ValueError, "unsubmitted"):
            check.exposure(samples, "A", 600000, 1200)

    def test_gate_must_observe_idle_slot(self):
        for values in [[1, 0, 0], [0, 1, 0], [0, 0, 1]]:
            with (
                self.subTest(values=values),
                self.assertRaisesRegex(ValueError, "unavailable"),
            ):
                check.calls(
                    "idle", "short", [[0, 90, "poll", *values], [91, 99, "new", "A", 3]]
                )

    def test_strict_display_identity(self):
        with self.assertRaisesRegex(ValueError, "replacement"):
            check.calls(
                "instant",
                "long",
                [[0, 1000, "new", "A", 32], [100001, 100003, "edit", "AB", 33]],
            )
        with self.assertRaisesRegex(ValueError, "not eligible"):
            check.calls(
                "instant",
                "remove",
                [[0, 1000, "new", "A", 32], [401001, 401003, "edit", "AB", 32]],
            )

    def test_adding_a_new_product_does_not_restart_another_timer(self):
        lane = check.live.Lane(None, "idle", "long", 0)
        with (
            patch.object(lane, "empty", return_value=True),
            patch.object(lane, "issue", return_value=9) as issue,
            patch.object(
                lane, "stamp", side_effect=[0, 100000, 250000, 700000, 800000, 950000]
            ),
            patch.object(lane, "close") as close,
        ):
            for _ in range(6):
                lane.step()
        self.assertEqual(
            [c.args for c in issue.call_args_list],
            [("A", 0), ("AB", 9), ("ABC", 9), ("BC", 9), ("C", 9)],
        )
        close.assert_called_once_with("panel", 9)

    def test_waiting_for_a_slot_drops_ineligible_rows(self):
        lane = check.live.Lane(None, "idle", "remove", 0)
        with (
            patch.object(lane, "empty", side_effect=[False, True]),
            patch.object(lane, "issue", return_value=7) as issue,
            patch.object(lane, "stamp", side_effect=[250000, 850000]),
        ):
            lane.step()
            lane.step()
        issue.assert_called_once_with("A", 0)

    def test_capture_has_no_user_session_or_endpoint(self):
        args = capture.command()
        for flag in (
            "--unshare-all",
            "--new-session",
            "--clearenv",
            "--die-with-parent",
        ):
            self.assertIn(flag, args)
        for path in (
            "/home",
            "/run/user",
            "DISPLAY",
            "DBUS_SESSION_BUS_ADDRESS",
            "WAYLAND_DISPLAY",
        ):
            self.assertNotIn(path, args)
        self.assertIn("/tmp/.X11-unix", args)


class ReceiptTests(unittest.TestCase):
    def test_offline(self):
        with patch.object(
            capture.subprocess, "check_output", side_effect=AssertionError
        ):
            data = check.compute()
        self.assertEqual(set(data), set(check.live.MODES))
        for m in data.values():
            self.assertEqual(m["valid"], 48)
            self.assertLessEqual(m["sensitivity"]["500"], m["ack"])
            self.assertEqual(
                sum(t[0] for t in m["byScene"].values()), m["sensitivity"]["500"]
            )
            self.assertEqual(sum(t[1] for t in m["byScene"].values()), 48)

    def test_measured_comparison_uses_all_eligible_items(self):
        data = check.compute()
        self.assertEqual(
            [m["sensitivity"]["500"] for m in data.values()], [33, 24, 36, 45, 39]
        )
        self.assertEqual(data["fifo"]["beforeMs"]["ack"]["100"], 48)
        self.assertEqual(data["fifo"]["beforeMs"]["first"]["100"], 9)
        self.assertEqual(data["idle"]["calls"]["poll"], 199)
        self.assertEqual(sum(m["unknown"] for m in data.values()), 4)
        self.assertEqual(sum(m["late"] + m["afterRevoke"] for m in data.values()), 0)
        self.assertEqual(data["priority"]["byScene"]["busy"], [6, 9, 3])
        self.assertEqual(data["idle"]["byScene"]["late"], [6, 9, 0])
        self.assertEqual(data["native"]["byScene"]["late"], [0, 9, 0])
        self.assertTrue(all(m["byScene"]["long"] == [9, 9, 3] for m in data.values()))

    def test_digest_and_trial_integrity(self):
        with (
            patch.object(type(capture.OUT), "read_bytes", return_value=b"{}"),
            self.assertRaisesRegex(ValueError, "pinned"),
        ):
            check.compute()
        doc = json.loads(capture.OUT.read_bytes())
        doc["trials"][0]["lanes"].pop("priority")
        with self.assertRaisesRegex(ValueError, "mode"):
            check.audit(doc)

    def test_price_error_and_screen_calibration(self):
        doc = json.loads(capture.OUT.read_bytes())
        lane = doc["trials"][0]["lanes"]["instant"]
        lane["frames"][45][2] = "wrongC"
        with self.assertRaisesRegex(ValueError, "price"):
            check.audit(doc)
        doc["templates"][0].popitem()
        with self.assertRaisesRegex(ValueError, "row"):
            check.audit(doc)


if __name__ == "__main__":
    unittest.main()
