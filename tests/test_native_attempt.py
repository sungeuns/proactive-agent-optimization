"""Exercise calendar bookkeeping with simulated traces and no native processes."""

import io
import json
import sys
import tempfile
import unittest
from contextlib import nullcontext, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

from optional import native_trials as trials
from pilot.display import grade


def simulated_block(folder, screens, number, start, lag, offset):
    trace = [[-1, "blank"], [0, "blank"], [1, "exact"], [2, "unknown"], [100, "blank"]]
    evidence = grade(samples=trace, start=0, end=100)
    cases = [
        {"arm": arm, "reader": reader, "evidence": evidence}
        for arm in ("A", "B")
        for reader in ("limited", "strong")
    ]
    return {"activated": 0, "deadline": 100, "cases": cases}, [trace] * 4


class NativeAttemptTests(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name)
        for name in ("calendar", "clock-limited", "clock-strong"):
            (self.root / f"{name}.json").write_text('{"prior":true}')
        screen = Mock(templates={})
        screen.state.return_value = "blank"
        for p in (
            patch.object(trials, "ART", self.root),
            patch.object(trials, "desktop", return_value=nullcontext(screen)),
            patch.object(trials, "launch", side_effect=simulated_block),
            patch.object(sys, "argv", ["trial", "calendar", "--rounds", "1"]),
        ):
            p.start()
            self.addCleanup(p.stop)

    def test_first_lane_fails_after_plan_is_frozen(self):
        def fail():
            for path in self.root.glob("*.json"):
                data = json.loads(path.read_text())
                self.assertEqual(data["status"], "pending")
                self.assertEqual(len(data["plan"]), len(trials.BLOCKS))
                self.assertEqual(data["plan"][0]["id"], "P001")
                self.assertEqual(
                    [(p["start_s"], p["lag_ms"], p["offset_s"]) for p in data["plan"]],
                    list(trials.BLOCKS),
                )
            raise RuntimeError("sensitive details")

        trials.desktop.side_effect = fail
        with self.assertRaises(RuntimeError):
            trials.main()
        for path in self.root.glob("*.json"):
            data = json.loads(path.read_text())
            self.assertEqual(data["status"], "aborted")
            self.assertEqual(data["completed_blocks"], 0)
            self.assertNotIn("sensitive", path.read_text())

    def test_interrupt_preserves_attempt_count(self):
        trials.launch.side_effect = [
            simulated_block(*([None] * 6)),
            KeyboardInterrupt(),
        ]
        with redirect_stdout(io.StringIO()), self.assertRaises(KeyboardInterrupt):
            trials.main()
        data = json.loads((self.root / "calendar.json").read_text())
        self.assertEqual(data["status"], "aborted")
        self.assertEqual(data["completed_blocks"], 1)
        self.assertEqual(len(data["plan"]), len(trials.BLOCKS))

    def test_completed_schema_and_log_use_same_strict_outcome(self):
        with redirect_stdout(io.StringIO()) as output:
            trials.main()
        data = json.loads((self.root / "calendar.json").read_text())
        self.assertEqual(
            data.keys(), {"virtual", "rounds", "templates", "blocks", "paired"}
        )
        self.assertEqual(data["blocks"][0]["cases"][0]["evidence"]["outcome"], "hit")
        self.assertNotIn("=hit", output.getvalue())
        self.assertEqual(output.getvalue().count("=unknown"), len(trials.BLOCKS) * 4)
        for reader in ("limited", "strong"):
            raw = (self.root / f"clock-{reader}.json").read_bytes()
            self.assertEqual(
                json.loads(raw).keys(), {"max_gap", "plan", "observations"}
            )
            self.assertEqual(trials.compare(raw), data["paired"][reader]["summary"])
