"""Verify the recorded native MCP run without starting an agent or needing Node."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from optional import catch_renew_charge_host as host
from optional import skill_openclaw


class TestChargeHost(unittest.TestCase):
    def test_publication_restart_and_one_won(self):
        r = host.read()["host"]
        self.assertEqual(r["current"], {"estimate": 99100, "count": 0})
        self.assertEqual(r["superseded"], {"estimate": 99000, "count": 5})
        before, pending, restarted, after = r["snapshots"]
        self.assertEqual((r["sessions"], r["reads"]), (2, 4))
        self.assertEqual((before, after), ([], []))
        self.assertEqual(pending, restarted)
        self.assertEqual(
            [r["outcomes"][sku] for sku in restarted],
            ["exact", "held", "revised", "held", "held"],
        )
        self.assertEqual(r["repeats_blocked"], len(restarted))
        self.assertEqual((r["model_calls"], r["tools"], r["sent"]), (0, 0, 0))

    def test_tampered_record_or_source_rejected(self):
        for path, value in [
            ("host.interfaces", ["lo", "eth0"]),
            ("host.sent", False),
            ("host.repeats_blocked", 4),
            ("sources.script", "changed"),
        ]:
            doc = host.read()
            section, field = path.split(".")
            doc[section][field] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                host.verify(doc)
        doc = host.read()
        doc["host"]["outcomes"]["OW-E"] = "revised"
        with self.assertRaises(ValueError):
            host.verify(doc)

    def test_sandbox_command_without_local_installation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            runtime = root / "openclaw" / "openclaw.mjs"
            runtime.parent.mkdir()
            paths = {
                "openclaw": runtime,
                "node": root / "node",
                "bwrap": root / "bwrap",
            }
            for p in paths.values():
                p.touch()
            with patch.object(skill_openclaw, "installed", paths.__getitem__):
                cmd = host.sandbox()
            self.assertEqual(cmd[0], paths["bwrap"])
            self.assertEqual(cmd[-3:], ["--", "/lab/node", "/lab/worker.cjs"])
            for flag in ("--unshare-net", "--unshare-pid", "--clearenv"):
                self.assertIn(flag, cmd)
            self.assertNotIn("--bind", cmd)
            env = {
                cmd[i + 1]: cmd[i + 2] for i, arg in enumerate(cmd) if arg == "--setenv"
            }
            self.assertEqual(env["HOME"], "/tmp/home")
            self.assertEqual(env["OPENCLAW_CONFIG_PATH"], "/tmp/config.json")
            self.assertEqual(env["OPENCLAW_SKIP_CHANNELS"], "1")
            binds = {
                cmd[i + 2]: cmd[i + 1]
                for i, arg in enumerate(cmd)
                if arg == "--ro-bind"
            }
            for name, path in host.APPS.items():
                self.assertEqual(binds[f"/lab/{name}.py"], path)
            self.assertEqual(binds["/lab/worker.cjs"], host.WORKER)
