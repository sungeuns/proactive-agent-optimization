"""The offline timing report checks need no installed agent or network."""

import json
import unittest
from collections import Counter
from copy import deepcopy
from unittest.mock import patch

from optional import mobile_agent as lab


class MobileAgent(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = json.loads(lab.REPORT.read_bytes())

    def test_archive_checks_current_package_without_host(self):
        with (
            patch("sys.argv", ["mobile_agent", "--check"]),
            patch("builtins.print"),
            patch.object(lab, "measure", side_effect=AssertionError),
        ):
            lab.main()
        self.assertFalse(self.report["dispatch"])
        self.assertEqual(self.report["direct_cli_matched"], 17)
        cases = self.report["openclaw_exec"]
        self.assertEqual(
            Counter(item["output"]["status"] for item in cases.values()),
            {"planned": 8, "too_short": 2, "invalid": 7},
        )
        self.assertEqual(
            cases[lab.EXAMPLE]["output"]["offsets_seconds"], [42885, 82785]
        )

    def test_completed_is_not_consent_or_success(self):
        cases = self.report["openclaw_exec"]
        for suffix in (" --approved", " --dir /tmp/forbidden"):
            rejection = cases[lab.EXAMPLE + suffix]
            self.assertEqual(rejection["tool_status"], "completed")
            self.assertEqual(rejection["exit_code"], 2)
            self.assertEqual(rejection["output"], {"status": "invalid"})

    def test_stale_or_inflated_claims_are_rejected(self):
        for path, value in (
            (["package_sha256"], "0" * 64),
            (["dispatch"], True),
            (["model_calls"], 1),
            (["workspace_additions"], []),
            (["openclaw_exec", lab.EXAMPLE, "output", "sent"], False),
            (["openclaw_exec", lab.EXAMPLE, "output", "armed"], True),
            (
                ["openclaw_exec", lab.EXAMPLE, "output", "offsets_seconds"],
                [42885, 82786],
            ),
            (["openclaw_exec", lab.EXAMPLE + " --approved", "exit_code"], 0),
        ):
            report = deepcopy(self.report)
            target = report
            for key in path[:-1]:
                target = target[key]
            target[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                lab.verify(report)
