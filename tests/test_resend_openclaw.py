"""Check local evidence without importing OpenClaw or starting a gateway."""

import json
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from optional import resend_openclaw as lab


class ResendOpenClawTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.saved = json.loads(lab.OUT.read_bytes())
        lab.verify(cls.saved)
        cls.runs = cls.saved["openclaw_exec"]

    def test_separate_replays_match(self):
        self.assertEqual(len(self.runs), 12)
        self.assertEqual(self.runs, self.saved["manual"])
        self.assertEqual(self.runs["initial"]["files"], ["one.html"])
        self.assertEqual(
            self.runs["late"]["files"], ["one.html", "three.html", "two.html"]
        )

    def test_latest_must_be_provided(self):
        for name in ("correction", "late", "repeat", "reopen"):
            self.assertEqual(self.runs[name]["result"]["revision"], 2)
            self.assertEqual(
                self.runs[name]["result"]["candidates"][0]["estimate"], 95000
            )
        self.assertEqual(
            self.runs["forgotten"]["result"], self.runs["initial"]["result"]
        )
        self.assertEqual(
            self.runs["forgotten"]["result"]["candidates"][0]["estimate"], 90000
        )

    def test_completed_does_not_mean_zero_exit(self):
        for name in ("overwrite", "conflict"):
            self.assertEqual(self.saved["statuses"][name], "completed")
            self.assertEqual(self.runs[name]["exit"], 2)
            self.assertEqual(self.runs[name]["files"], self.runs["late"]["files"])

    def test_no_file_or_candidate_when_blocked(self):
        for name in ("quiet", "revoked", "offer_end", "approval_end"):
            self.assertEqual(self.runs[name]["result"]["candidates"], [])
            self.assertNotIn("forbidden.html", self.runs[name]["files"])

    def test_reject_modified_observations(self):
        for path, key, value in (
            ((), "interfaces", ["lo", "eth0"]),
            ((), "model_calls", False),
            ((), "live_gateway", True),
            ((), "readonly", False),
            (("manual", "late", "result"), "revision", 1),
            (("openclaw_exec", "conflict"), "exit", 0),
            (("openclaw_exec", "quiet"), "files", ["forbidden.html"]),
            (("statuses",), "overwrite", "failed"),
        ):
            with self.subTest(path=path, key=key):
                data = deepcopy(self.saved)
                node = data
                for part in path:
                    node = node[part]
                node[key] = value
                with self.assertRaises(ValueError):
                    lab.verify(data)

    def test_sandbox_uses_known_files_and_fresh_environment(self):
        with TemporaryDirectory() as base:
            root = Path(base).resolve()
            for name in ("bwrap", "node", "openclaw"):
                (root / name).touch()
            (root / "package.json").write_text(
                json.dumps({"name": "openclaw", "version": lab.VERSION})
            )
            with patch.object(lab, "installed", side_effect=lambda x: root / x):
                command = lab.sandbox()
        self.assertEqual(command[-3:], ["--", "/lab/node", "/lab/worker.cjs"])
        for item in (
            "--clearenv",
            "--unshare-net",
            "--unshare-pid",
            "--remount-ro",
            "--unshare-ipc",
        ):
            self.assertIn(item, command)
        self.assertNotIn("--bind", command)
        mounts = [command[i + 2] for i, x in enumerate(command) if x == "--ro-bind"]
        self.assertEqual(len(mounts), 15)
        self.assertNotIn("/tmp/workspace/examples/resend/measured.json", mounts)
        self.assertNotIn(lab.ROOT, command)
