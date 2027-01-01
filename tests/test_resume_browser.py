"""Offline checks of interruption evidence without Chromium or Playwright."""

import json
import unittest
from collections import Counter
from copy import deepcopy
from unittest.mock import patch

from optional import resume_browser as probe


class ResumeBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = json.loads(probe.REPORT.read_bytes())
        cls.rows = cls.report["trials"]

    def test_complete_matrix_and_crashes(self):
        with patch.object(
            probe, "measure", side_effect=AssertionError("Offline replay only")
        ):
            probe.verify(self.report)
        self.assertEqual(len(self.rows), 48)
        self.assertEqual(
            Counter(t["signal"] for t in self.rows), {"SIGKILL": 24, None: 24}
        )
        initial = []
        for row in self.rows:
            self.assertEqual(row["mode"] == "page", row["sameWorker"])
            self.assertTrue(row["restored"])
            self.assertEqual(row["initial"]["inbox"], row["before"]["inbox"])
            initial.extend(row["initial"]["inbox"])
        self.assertEqual(len(initial), 144)
        for mode in ("page", "crash"):
            matching = [t for t in self.rows if t["mode"] == mode]
            self.assertEqual(
                Counter(t["stage"] for t in matching),
                {"queued": 15, "before": 3, "lost": 3, "sent": 3},
            )
            self.assertEqual(
                Counter(t["recovery"]["attempts"][0]["id"] for t in matching),
                {"watch-hold": 8, "watch-retry": 8, "watch-ledger": 8},
            )

    def test_api_completions_and_retained_records_are_different(self):
        for policy, expected, retained in (
            ("retry", (0, 12, 12), 24),
            ("ledger", (0, 21, 3), 21),
            ("hold", (6, 18, 0), 12),
        ):
            key = "watch-" + policy
            completions = Counter()
            present = 0
            for row in self.rows:
                if row["scenario"] != "valid":
                    continue
                before = sum(
                    c["result"] == "resolved" and c["id"] == key
                    for c in row["before"]["calls"]
                )
                replay = sum(
                    c["id"] == key
                    and bool(c["call"])
                    and c["call"]["result"] == "resolved"
                    for c in row["recovery"]["attempts"]
                )
                completions[before + replay] += 1
                tags = [v[0] for v in row["final"]["records"]]
                self.assertEqual(len(tags), len(set(tags)))
                present += int(key in tags)
            self.assertEqual(tuple(completions[k] for k in (0, 1, 2)), expected)
            self.assertEqual(present, retained)

    def test_ambiguous_cut_has_identical_recovery_inputs(self):
        def get(stage, mode, offset):
            return next(
                t
                for t in self.rows
                if t["mode"] == mode and t["stage"] == stage and t["offset"] == offset
            )

        def state(t):
            data = deepcopy(t["initial"])
            data.pop("at")
            for row in data["inbox"] + data["current"]:
                row.pop("until")
            return data

        for i in range(3):
            before = get("before", "crash", i)
            lost = get("lost", "crash", i)
            self.assertFalse(before["before"]["calls"])
            self.assertEqual(len(lost["before"]["calls"]), 3)
            self.assertEqual(state(before), state(lost))
            self.assertEqual(
                [a["action"] for a in before["recovery"]["attempts"]],
                [a["action"] for a in lost["recovery"]["attempts"]],
            )
            page = get("lost", "page", i)
            self.assertEqual(len(page["initial"]["records"]), 3)
            self.assertEqual(
                Counter(a["action"] for a in page["recovery"]["attempts"]),
                {"show": 1, "reconciled": 2},
            )

    def test_no_guarded_attempt_on_failed_controls(self):
        reasons = {
            "revoke": "revoked",
            "expired": "expired",
            "stale": "stale",
            "denied": "denied",
        }
        bad = Counter()
        for row in self.rows:
            case = row["scenario"]
            if case == "valid":
                continue
            for attempt in row["recovery"]["attempts"]:
                if attempt["id"] == "watch-retry":
                    bad[attempt["call"]["result"]] += 1
                else:
                    self.assertEqual(attempt["action"], reasons[case])
                    self.assertIsNone(attempt["call"])
            self.assertEqual(
                [r[0] for r in row["final"]["records"]],
                [] if case == "denied" else ["watch-retry"],
            )
        self.assertEqual(bad, {"resolved": 18, "TypeError": 6})

    def test_reject_altered_observations(self):
        for path, value in (
            ((0, "before", "permission"), "denied"),
            ((1, "before", "inbox", 0, "attempted"), False),
            ((2, "initial", "records"), []),
            ((2, "recovery", "attempts", 0, "found"), []),
            ((3, "before", "calls", 0, "result"), "TypeError"),
            ((4, "recovery", "permission"), "granted"),
            ((5, "recovery", "current", 0, "approved"), True),
            ((6, "initial", "at"), 0),
            ((7, "recovery", "current", 1, "version"), 1),
            ((9, "sameWorker"), True),
            ((10, "signal"), None),
            ((10, "before", "calls"), []),
            ((10, "recovery", "attempts", 0, "action"), "show"),
            ((10, "recovery", "attempts", 1, "call"), None),
            ((10, "final", "records"), []),
            ((11, "initial", "inbox", 0, "state"), "pending"),
        ):
            altered = deepcopy(self.rows[path[0]])
            target = altered
            for field in path[1:-1]:
                target = target[field]
            target[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                probe.verify_trial(altered)
