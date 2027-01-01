"""Offline checks of persisted SQLite crash and overlap receipts; no child processes."""

import unittest
from collections import Counter
from copy import deepcopy
from unittest.mock import patch

from optional import catch_renew_keepsake_crash as crash


class KeepsakeCrashTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch("subprocess.run", side_effect=AssertionError("offline only")):
            cls.data = crash.read()
            cls.result = crash.audit(cls.data)
            cls.overlap = crash.read_overlap()
            cls.race = crash.audit_overlap(cls.overlap)

    def test_guest_witnesses_and_process_matrix(self):
        self.assertEqual(self.result["children"], 144)
        self.assertEqual(
            self.result["checks"],
            {"cartRows": 768, "witnesses": 13846, "finalEligible": 94},
        )
        for mode in ("delete", "wal"):
            counts = self.result["modes"][mode]
            self.assertEqual(counts["kills"], 36)
            self.assertEqual(counts["rolledBack"], 24)
            self.assertEqual(counts["alreadyCommitted"], 12)
            self.assertEqual(counts["resumed"], 36)

    def test_wal_file_does_not_include_the_last_commit(self):
        modes = self.result["modes"]
        self.assertEqual((modes["delete"]["bare"], modes["wal"]["bare"]), (12, 0))
        for totals in modes.values():
            self.assertEqual((totals["backup"], totals["bareRetry"]), (12, 12))

    def test_consistent_rollback_and_missed_hold_are_detectable_only_with_external_evidence(
        self,
    ):
        self.assertEqual(
            self.result["probes"],
            {
                "blocked": 92,
                "sameRetry": 4,
                "oldTogether": 4,
                "oldRetimed": 4,
                "missedHold": 4,
            },
        )
        run = self.data["runs"][0]
        changed = run["challenges"][0]
        actual = crash.feed.decode(run["reference"][4]["packet"].encode())
        altered = crash.feed.decode(changed["branchPacket"].encode())
        self.assertEqual(actual["items"], altered["items"])
        self.assertNotEqual(actual["breaks"], altered["breaks"])

    def test_missing_input_and_wrong_replay_never_publish(self):
        for run in self.data["runs"]:
            for challenge in run["challenges"]:
                for key in crash.BLOCKED:
                    self.assertEqual(challenge["outcomes"][key][0], "blocked", key)

    def test_receipts_bind_worker_pid_stage_and_state(self):
        run = self.data["runs"][0]
        condition = ("wal", 3, "committed")
        saved = next(
            r for r in run["cases"] if (r["journal"], r["rev"], r["stage"]) == condition
        )
        for field, change in [
            (
                "same pid",
                lambda r: r["again"]["events"][0].__setitem__(
                    0, r["lost"]["events"][0][0]
                ),
            ),
            ("graceful", lambda r: r["lost"].update(code=0)),
            ("time", lambda r: r["again"].update(start=r["lost"]["end"])),
            ("phase", lambda r: r["lost"]["events"].pop()),
            ("retry", lambda r: r["again"]["events"][-1][-1].update(marker="wrong")),
            (
                "old row",
                lambda r: r["copies"].update(
                    recovered=crash.row_hash(run["reference"][1])
                ),
            ),
            ("bare", lambda r: r["copies"].update(bare=r["copies"]["backup"])),
            ("sidecar", lambda r: r["copies"]["bytes"].pop("-wal")),
            ("storage", lambda r: r["restored"].reverse()),
            ("final", lambda r: r.update(final="wrong")),
        ]:
            with self.subTest(field=field):
                row = deepcopy(saved)
                change(row)
                with self.assertRaises(ValueError):
                    crash.verify_case(
                        row,
                        condition,
                        run["reference"],
                        0,
                        {self.data["parent"]},
                        Counter(),
                    )

    def test_input_or_baseline_drift_is_rejected(self):
        data = deepcopy(self.data)
        data["sources"].clear()
        with self.assertRaises(ValueError):
            crash.audit(data)
        data = deepcopy(self.data)
        data["runs"][0]["reference"][0]["payload"] = "00"
        with self.assertRaises(ValueError):
            crash.audit(data)

    def test_interleavings(self):
        self.assertEqual(
            self.race,
            {
                "pendingReads": 32,
                "identical": 16,
                "rejectedConflict": 8,
                "differentWinner": 8,
            },
        )
        data = deepcopy(self.overlap)
        data["rows"][0]["newVisible"] = True
        with self.assertRaises(ValueError):
            crash.audit_overlap(data)

    def test_cart_discontinuity_and_join_boundary(self):
        witness = crash.design.witness
        self.assertIsNone(witness([101, None, 100], 1, 100))
        self.assertEqual(witness([101, None, 102, 100], 2, 100), 3)
        self.assertIsNone(witness([101, 100, 100], 2, 100))
        self.assertEqual(witness([101, 100, 100], 1, 100), 1)
        self.assertIsNone(witness([101, None], 1, 100))
        self.assertIsNone(witness([101, 101], 1, 100))


if __name__ == "__main__":
    unittest.main()
