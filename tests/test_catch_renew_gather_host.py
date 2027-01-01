"""Verify the recorded native MCP run without starting an agent or needing Node."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from optional import catch_renew_gather_host as host
from optional import skill_openclaw


class TestGatherHost(unittest.TestCase):
    def test_restart_recovery_and_revoked_watch(self):
        r = host.read()["host"]
        initial, sale, changed, restart, protected, revoked, restored, final = r[
            "snapshots"
        ]
        self.assertEqual(initial, [])
        self.assertEqual(len(sale), 6)
        self.assertEqual((r["sessions"], r["reads"]), (2, 8))
        self.assertEqual([v["to"] for v in r["revisions"]], [2, 3, 4])
        self.assertEqual([len(v["changed"]) for v in r["revisions"]], [6, 2, 2])
        self.assertEqual(set(sale) - set(changed), {"OW-C", "OW-F"})
        self.assertFalse(r["hold"]["available"])
        self.assertTrue(r["fee"]["available"])
        self.assertEqual(r["fee"]["price"] - r["hold"]["price"], 1)
        self.assertEqual(changed, restart)
        self.assertEqual(restart, protected)
        self.assertEqual(set(changed) - set(revoked), {"OW-E"})
        self.assertEqual(set(restored) - set(revoked), {"OW-C", "OW-F"})
        self.assertEqual(set(sale) - set(restored), {"OW-E"})
        self.assertEqual(restored, final)
        self.assertEqual(len(r["rejected"]), 6)
        self.assertEqual((r["model_calls"], r["tools"], r["sent"]), (0, 0, 0))

    def test_tampered_record_or_source_rejected(self):
        for path, value in [
            ("host.interfaces", ["lo", "eth0"]),
            ("host.sent", False),
            ("host.rejected", []),
            ("sources.script", "changed"),
        ]:
            doc = host.read()
            section, field = path.split(".")
            doc[section][field] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                host.verify(doc)
        doc = host.read()
        doc["host"]["snapshots"][-1].append("OW-E")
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
