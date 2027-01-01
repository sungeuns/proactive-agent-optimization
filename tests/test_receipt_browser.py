"""Check six archived headless trials, without opening any browser."""

import json
import unittest
from copy import deepcopy
from unittest.mock import patch

from optional import receipt_browser as probe


class BrowserReceipts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = json.loads(probe.REPORT.read_bytes())
        cls.full = []
        cls.shell = []
        for trial in cls.report["trials"]:
            events = {e["name"]: e for e in trial["events"]}
            (cls.full if trial["engine"] == "chromium" else cls.shell).append(events)

    def test_offline_replay(self):
        with (
            patch.object(
                probe, "measure", side_effect=AssertionError("No live browser")
            ),
            patch.object(
                probe.subprocess, "Popen", side_effect=AssertionError("No subprocess")
            ),
        ):
            probe.verify(self.report)
        self.assertEqual((len(self.full), len(self.shell)), (3, 3))
        self.assertEqual(sum(len(t) for t in self.full + self.shell), 126)

    def test_permission_disagreement_and_revocation(self):
        for group, permitted in ((self.full, True), (self.shell, False)):
            attempts = [
                e
                for t in group
                for e in t.values()
                if e["op"] == "show"
                and e["status"] != "expired"
                and e["requested"] == "granted"
            ]
            self.assertEqual(len(attempts), 27)
            for e in attempts:
                self.assertEqual(e["permissionState"], "granted")
                self.assertEqual(e["permission"], "granted" if permitted else "denied")
                self.assertEqual(e["status"], "resolved" if permitted else "rejected")
            for events in group:
                for stage in ("denied", "revoked"):
                    self.assertEqual(events[stage]["error"], "TypeError")
                    self.assertEqual(events[stage]["records"], [])
                self.assertEqual(
                    events["regranted"]["filtered"], [85000] if permitted else []
                )
                self.assertEqual(events["cleanup"]["records"], [])

    def test_replacements_and_background_work(self):
        for t in self.full:
            self.assertEqual(t["new_page"]["records"], t["peer"]["records"])
            self.assertEqual(t["new_worker"]["records"], t["repeat"]["records"])
            self.assertNotEqual(t["new_worker"]["instance"], t["repeat"]["instance"])
            self.assertEqual(t["no_sender"]["windows"], 0)
            self.assertLess(t["no_sender"]["closed"], t["no_sender"]["started"])
            for stage, amount in (
                ("new_page", 90000),
                ("replace", 88000),
                ("repeat", 88000),
                ("no_sender", 87000),
                ("old_retry", 90000),
                ("repair", 87000),
            ):
                rows = t[stage]["records"]
                self.assertEqual(
                    [(r["tag"], r["data"]["total"]) for r in rows],
                    [("a", amount), ("b", 75000)],
                )
                self.assertEqual(t[stage]["filtered"], [amount])
            self.assertEqual([n["tag"] for n in t["close_peer"]["records"]], ["a"])

    def test_expiry_and_relaunch(self):
        for events in self.full:
            expiry = events["short_lived"]["until"]
            self.assertLess(events["short_lived"]["checked"], expiry)
            self.assertGreaterEqual(events["past_deadline"]["started"], expiry)
            self.assertEqual(events["past_deadline"]["filtered"], [99000])
            self.assertEqual(events["expired_attempt"]["status"], "expired")
            self.assertEqual(events["close_expired"]["filtered"], [])
            self.assertEqual(len(events["close_expired"]["records"]), 1)
            for stage in ("reopened", "reopened_later"):
                self.assertEqual(events[stage]["permission"], "granted")
                self.assertEqual(events[stage]["records"], [])

    def test_tampering_fails(self):
        for engine, path, value in (
            (0, (0, "status"), "resolved"),
            (0, (3, "records"), []),
            (0, (4, "records", 0, "body"), "KRW 90000"),
            (0, (5, "filtered"), [88000, 88000]),
            (0, (6, "generation"), "1"),
            (0, (7, "windows"), 1),
            (0, (7, "closed"), 0),
            (0, (8, "pageRecords", 0, "data", "total"), 87000),
            (0, (11, "until"), 0),
            (0, (13, "status"), "resolved"),
            (0, (15, "instance"), 2),
            (0, (19, "records"), []),
            (1, (1, "permissionState"), "denied"),
            (1, (1, "permission"), "granted"),
        ):
            trial = deepcopy(self.report["trials"][engine])
            target = trial["events"]
            for k in path[:-1]:
                target = target[k]
            target[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                probe.verify_trial(trial)
