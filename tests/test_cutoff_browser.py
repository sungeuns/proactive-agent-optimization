"""Check recorded service worker observations without starting a browser or server."""

import json
import unittest

from optional import cutoff_browser as browser


class CutoffBrowserTest(unittest.TestCase):
    def setUp(self):
        self.report = json.loads(browser.REPORT.read_bytes())
        self.summary = browser.verify(self.report)

    def test_late_close_loses_replacement_even_with_an_old_handle(self):
        self.assertEqual(self.summary["profiles"], 30)
        for r in self.report["races"]:
            with self.subTest(reason=r["reason"], amount=r["amount"]):
                self.assertEqual(r["priorGeneration"], 1)
                self.assertEqual(browser.tags(r["renewed"])["held"][0], 2)
                self.assertNotIn("held", browser.tags(r["after"]))
                self.assertNotIn("tag", browser.tags(r["after"]))
                self.assertEqual(r["immediate"], r["after"])

    def test_generation_and_order_hold_up_under_both_prices(self):
        for amount, remaining in self.summary["retained"].items():
            self.assertEqual(remaining["price"], 0 if amount == "90000" else 6)
            for policy in ("serial", "version", "unique2"):
                self.assertEqual(remaining[policy], 6)
        for r in self.report["races"]:
            self.assertEqual(r["drained"], 0)
            self.assertTrue({"unique1", "unique2"} <= browser.tags(r["renewed"]).keys())
            self.assertNotIn("unique1", browser.tags(r["after"]))

    def test_service_worker_termination_interrupts_expiry(self):
        timers = self.summary["timer"]
        self.assertEqual(
            timers["active"]["remaining"], {"marker": 3, "timer": 0, "other": 3}
        )
        self.assertEqual(
            timers["stopped"]["remaining"], {"marker": 3, "timer": 3, "other": 3}
        )
        self.assertEqual(timers["active"]["swept"], 3)
        self.assertEqual(timers["stopped"]["swept"], 6)
        self.assertEqual(len(timers["active"]["close_attempt_ms"]), 3)
        self.assertEqual(timers["stopped"]["close_attempt_ms"], [])

    def test_browser_shutdown_loses_even_the_unexpired_control(self):
        restart = self.summary["timer"]["restart"]
        self.assertEqual(restart["remaining"], {"marker": 0, "timer": 0, "other": 0})
        self.assertEqual(restart["swept"], 0)
        self.assertEqual(restart["close_attempt_ms"], [])

    def test_background_withdrawal_needs_a_live_request(self):
        for mode, r in self.summary["remote"].items():
            self.assertEqual(r["closed_before_sync"], 3 if mode == "listen" else 0)
            self.assertEqual(r["closed_at_sync"], 0 if mode == "listen" else 3)
        for r in self.report["revocations"]:
            self.assertLess(r["sync"]["at"], r["until"])
            self.assertEqual(r["check"], [["other", 1, 90000, r["until"]]])

    def test_conflicting_page_or_wrong_generation_rejected(self):
        r = self.report["races"][0]
        r["check"][0][2] += 1
        with self.assertRaises(ValueError):
            browser.race(r)
        r["check"] = r["after"]
        r["priorGeneration"] = 2
        with self.assertRaises(ValueError):
            browser.race(r)

    def test_sweep_cannot_count_the_other_watch_as_expired(self):
        r = self.report["timeouts"][0]
        r["sweep"]["closed"].append("other")
        with self.assertRaises(ValueError):
            browser.timing(r)

    def test_no_early_credit_after_a_manual_sync(self):
        r = self.report["revocations"][0]
        r["outcome"]["at"] = r["sync"]["at"] + 1
        with self.assertRaises(ValueError):
            browser.remote(r)

    def test_missing_scenario_fails_replay(self):
        self.report["timeouts"].pop()
        with self.assertRaises(ValueError):
            browser.verify(self.report)
