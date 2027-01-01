"""In-memory protocol and replay checks. No service or schedule is started."""

import io
import json
import unittest
from unittest.mock import patch

from optional.woo import trigger_replay as replay


class TriggerReplayTests(unittest.TestCase):
    def test_measured_cart_totals_match_the_replay(self):
        data = json.loads(replay.SOURCE.read_bytes())
        totals = replay.amounts(data)
        self.assertEqual(totals, [140000, 104999, 90000])
        report = replay.summary(totals, [0, 0, 1], [True])
        self.assertEqual(report, json.loads(replay.REPORT.read_bytes()))
        for n in totals:
            self.assertNotIn(str(n), replay.SCRIPT)
        data["shipping"]["audit"]["live"]["total"] = 99999
        with self.assertRaises(ValueError):
            replay.amounts(data)

    def test_reject_early_or_missing_run_and_tool_exposure(self):
        for calls, counts in [
            ([True], [0, 1, 1]),
            ([True, True], [0, 1, 2]),
            ([False], [0, 0, 1]),
            ([], [0, 0, 0]),
        ]:
            with self.assertRaises(ValueError):
                replay.summary([140000, 104999, 90000], counts, calls)

    def test_only_one_argument_free_read_is_exposed(self):
        commands = [
            ("tools/list", {}),
            ("tools/call", {"name": "quote", "arguments": {}}),
            ("tools/call", {"name": "quote", "arguments": {"path": "other"}}),
            ("tools/call", {"name": "other", "arguments": {}}),
        ]
        requests = io.StringIO(
            "".join(
                json.dumps({"jsonrpc": "2.0", "id": i, "method": m, "params": args})
                + "\n"
                for i, (m, args) in enumerate(commands)
            )
        )
        reply = io.StringIO()
        with (
            patch.object(replay.sys, "stdin", requests),
            patch.object(replay.sys, "stdout", reply),
            patch.object(replay.Path, "read_text", return_value="90000") as read,
        ):
            replay.serve()
        read.assert_called_once()
        rows = [json.loads(line) for line in reply.getvalue().splitlines()]
        self.assertEqual([t["name"] for t in rows[0]["result"]["tools"]], ["quote"])
        self.assertEqual(rows[1]["result"]["structuredContent"], {"total": 90000})
        self.assertTrue(all("error" in row for row in rows[2:]))
