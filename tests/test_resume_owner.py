"""Recompute the paired page/worker evidence without launching a browser."""

import json
import unittest
from collections import Counter
from copy import deepcopy
from unittest.mock import patch

from optional import resume_owner as probe


class OwnerEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = json.loads(probe.REPORT.read_bytes())
        cls.rows = cls.result["trials"]

    def test_offline_reconstruction(self):
        with patch.object(probe, "measure", side_effect=AssertionError("No live run")):
            probe.verify(self.result)
        self.assertEqual(
            Counter(r["kind"] for r in self.rows),
            {
                k: 3
                for k in (
                    "live",
                    "before",
                    "after",
                    "newer",
                    "over",
                    "revoke",
                    "idle",
                    "crash",
                )
            },
        )
        for r in self.rows:
            self.assertEqual(len(r["final"]["rows"]), 2)
            self.assertEqual(r["seed"]["rows"], r["paused"]["rows"])

    def test_before_and_after_show(self):
        for case, slots, commits in (
            ("live", ["page", "worker"], ["page", "worker"]),
            ("before", ["worker"], ["worker"]),
            ("newer", ["worker"], ["worker"]),
            ("after", ["page", "worker"], ["worker"]),
        ):
            for r in self.rows:
                if r["kind"] != case:
                    continue
                self.assertEqual([n[0] for n in r["final"]["records"]], slots)
                self.assertEqual(
                    [n["id"] for n in r["final"]["rows"] if n["state"] == "sent"],
                    commits,
                )
                done = next(a for a in r["finished"] if a["id"] == "worker")
                self.assertEqual(done["finalWindows"], int(case == "live"))
                if case == "after":
                    self.assertLessEqual(done["call"]["end"], r["cut"])
                    self.assertLessEqual(r["released"], done["committed"])
                    self.assertEqual(r["paused"]["records"], r["final"]["records"])
                else:
                    self.assertGreaterEqual(done["call"]["start"], r["released"])
                    self.assertEqual(
                        done["records"][0][1],
                        "KRW 87000" if case == "newer" else "KRW 90000",
                    )

    def test_controls_and_stray_reads(self):
        for r in self.rows:
            kind = r["kind"]
            if kind in ("idle", "crash"):
                self.assertEqual(r["seed"]["rows"], r["final"]["rows"])
                self.assertFalse(r["reads"] or r["finished"] or r["final"]["records"])
                self.assertEqual(len(r["arrived"]), 2 if kind == "crash" else 0)
                self.assertEqual(r["signal"], "SIGKILL" if kind == "crash" else None)
            if kind in ("over", "revoke"):
                self.assertEqual(r["final"]["records"], [])
                self.assertIsNone(r["finished"][0]["call"])
                self.assertEqual(
                    r["final"]["rows"][1]["state"],
                    "withheld" if kind == "over" else "revoked",
                )
            if kind in ("before", "newer", "revoke", "over"):
                self.assertEqual([a["id"] for a in r["finished"]], ["worker"])
                # A delayed read can race the sender teardown. Either observation
                # must leave that sender's inbox pending, even on a fresh run.
                alternative = deepcopy(r)
                alternative["reads"] = [x for x in r["reads"] if x["id"] == "worker"]
                probe.verify_trial(alternative)
                alternative["reads"].append(
                    {**r["current"], "id": "page", "at": r["released"] + 3}
                )
                probe.verify_trial(alternative)

    def test_reject_changed_evidence(self):
        for path, value in (
            ((0, "order"), []),
            ((1, "cut"), 0),
            ((2, "paused", "records"), [1]),
            ((2, "finished", 0, "windows"), 1),
            ((2, "finished", 0, "permission"), "denied"),
            ((3, "final", "rows", 0, "state"), "sent"),
            ((3, "finished", 0, "committed"), 0),
            ((4, "current", "total"), 90000),
            ((4, "final", "records", 0, 1), "KRW 90000"),
            ((5, "finished", 0, "quote", "version"), 1),
            ((6, "current", "approved"), True),
            ((7, "signal"), None),
            ((7, "arrived"), []),
        ):
            row = deepcopy(self.rows[path[0]])
            target = row
            for key in path[1:-1]:
                target = target[key]
            target[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                probe.verify_trial(row)
