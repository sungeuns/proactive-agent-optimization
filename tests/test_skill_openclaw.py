"""Validate the isolated OpenClaw record without a host installation or network."""

import json
import unittest
from copy import deepcopy
from unittest.mock import patch

from optional import skill_openclaw as lab


class SkillOpenClaw(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = json.loads(lab.REPORT.read_bytes())

    def test_archived_check_never_invokes_openclaw(self):
        with (
            patch("sys.argv", ["skill_openclaw", "--check"]),
            patch("builtins.print"),
            patch.object(lab, "measure", side_effect=AssertionError),
            patch.object(lab, "installed", side_effect=AssertionError),
        ):
            lab.main()
        self.assertEqual(self.report["openclaw"], "2026.12.12")
        self.assertFalse(self.report["live_gateway"])
        self.assertEqual(self.report["model_calls"], 0)

    def test_discovery_execution_and_missing_script_are_separate(self):
        self.assertTrue(self.report["discovery"]["eligible"])
        self.assertFalse(self.report["expansion"]["dispatch"])
        controls = self.report["controls"]
        self.assertTrue(controls["missing_script_listed_in_prompt"])
        self.assertEqual(controls["missing_script_exit_code"], 2)
        self.assertTrue(controls["disabled_selection_blocked"])
        for mode in ("manual", "openclaw_exec"):
            result = self.report["execution"][mode]
            self.assertEqual(
                result["sequence"], ["above_limit", "candidate", "repeat", "stopped"]
            )
            self.assertEqual(result["total_krw"], 90000)
            self.assertEqual(result["sent"], 0)

    def test_reject_changed_claims_and_unexpected_fields(self):
        for group, field, value in (
            ("discovery", "eligible", False),
            ("discovery", "description", "different"),
            ("discovery", "listed", True),
            ("discovery", "filePath", "not for publication"),
            ("expansion", "dispatch", True),
            ("controls", "disabled_in_prompt", True),
            ("controls", "missing_script_exit_code", 0),
            ("execution", "openclaw_exec", None),
        ):
            changed = deepcopy(self.report)
            changed[group][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                lab.verify(changed)
        changed = deepcopy(self.report)
        for mode in ("manual", "openclaw_exec"):
            changed["execution"][mode]["sent"] = 1
        with self.assertRaises(ValueError):
            lab.verify(changed)
