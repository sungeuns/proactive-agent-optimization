"""Check recorded Hermes output with stdlib only. Never invoke Hermes here."""

import json
import unittest
from copy import deepcopy
from unittest.mock import patch

from optional import skill_hermes as probe


class HermesSkill(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.record = json.loads(probe.RESULT.read_bytes())
        cls.files = probe.skill_files()

    def test_offline_evidence(self):
        with (
            patch.object(probe, "capture", side_effect=AssertionError("No live run")),
            patch.object(
                probe.subprocess, "Popen", side_effect=AssertionError("No subprocess")
            ),
        ):
            probe.verify(self.record, self.files)
        self.assertEqual(self.record["before"], {"count": 0, "found": False})
        self.assertEqual(self.record["after_removal"], self.record["before"])
        self.assertEqual(self.record["listing"]["name"], "offerwatch")
        self.assertEqual(self.record["view"]["path"], "offerwatch/SKILL.md")
        self.assertEqual(
            self.record["view"]["linked_matches"],
            {"references/inputs.md": True, "scripts/watch.py": True},
        )
        self.assertTrue(self.record["view"]["matches_file"])

    def test_index_is_a_preview(self):
        index = self.record["prompt_index"]
        self.assertEqual(index["description_limit"], 60)
        self.assertLessEqual(len(index["package"]), 60)
        self.assertTrue(
            self.record["listing"]["description"].startswith(
                index["package"].removesuffix("...")
            )
        )
        self.assertEqual(
            self.record["listing"]["description"], self.record["view"]["description"]
        )
        self.assertNotIn("가격 알림", index["control"])
        self.assertIn("가격 알림", probe.CONTROL)
        self.assertIn("가격 알림", index["package"])
        self.assertIn("demo", index["package"])

    def test_explicit_tool_call_and_no_send(self):
        terminal = self.record["terminal"]
        self.assertEqual(terminal["selection"], "explicit")
        self.assertEqual(terminal["tool"], "terminal_tool")
        self.assertEqual(terminal["command"], "python3 -I -B scripts/watch.py demo")
        self.assertIn(terminal["command"], self.files["SKILL.md"].decode())
        self.assertEqual(terminal["exit_code"], 0)
        self.assertEqual(
            terminal["output"],
            {
                "status": "ok",
                "sequence": ["above_limit", "candidate", "repeat", "stopped"],
                "total_krw": 90000,
                "sent": 0,
            },
        )
        text = json.dumps(self.record)
        for path in ("/home/", "/lab/", "/tmp/", "/Users/"):
            self.assertNotIn(path, text)

    def test_reject_mixed_or_exaggerated_results(self):
        for path, value in (
            (("before", "found"), True),
            (("after_removal", "count"), 1),
            (("listing", "description"), ""),
            (("prompt_index", "description_limit"), 100),
            (("view", "matches_file"), False),
            (("view", "linked_matches", "scripts/watch.py"), False),
            (("view", "path"), "/tmp/other"),
            (("terminal", "selection"), "autonomous"),
            (("terminal", "command"), "unrelated"),
            (("terminal", "exit_code"), 1),
            (("terminal", "output", "total_krw"), 99999),
            (("terminal", "output", "sequence"), ["candidate"]),
            (("terminal", "output", "sent"), 1),
            (("terminal", "output", "sent"), False),
            (("trace",), "unfiltered"),
        ):
            altered = deepcopy(self.record)
            target = altered
            for field in path[:-1]:
                target = target[field]
            target[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                probe.verify(altered, self.files)
