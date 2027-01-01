"""Recorded OpenClaw isolation, local freshness and read-only bridge behavior."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from optional import catch_renew_resume_host as host
from optional import skill_openclaw
from tools import offerwatch_renew_resume as feed
from tools import offerwatch_renew_resume_device as recorder
from tools import offerwatch_renew_resume_mcp as mcp


class TestResumeHost(unittest.TestCase):
    def test_resume_modes_revoke_and_expiry(self):
        trace = host.read()["host"]
        self.assertEqual((trace["sessions"], trace["reads"]), (2, 11))
        self.assertEqual(
            (trace["model_calls"], trace["tools"], trace["sent"]), (0, 0, 0)
        )
        self.assertEqual(trace["states"].count("hold"), 4)
        snapshots = trace["snapshots"]
        self.assertEqual(snapshots[2], ["OW-B", "OW-C", "OW-D", "OW-E"])
        self.assertEqual(snapshots[3], snapshots[2])
        self.assertEqual(set(snapshots[3]) - set(snapshots[4]), {"OW-D"})
        self.assertEqual(snapshots[4], snapshots[7])
        self.assertEqual(set(snapshots[7]) - set(snapshots[8]), {"OW-B"})
        self.assertEqual(snapshots[8], snapshots[9])
        self.assertEqual(snapshots[10], [])
        for available, subset in zip(trace["states"], snapshots, strict=True):
            if available == "hold":
                self.assertEqual(subset, [])
        self.assertEqual(
            trace["rejected"],
            [
                "mismatched_head",
                "rollback",
                "different_total",
                "old_quote",
                "duplicate",
                "expired",
            ],
        )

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


class TestLocal(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db, self.packet, self.head = self.paths = [
            Path(temp.name) / name
            for name in ("private.db", "current.json", "marker.json")
        ]
        current = None
        for rev, price, held in ((1, 101, 0), (2, 103, 0), (3, 103, 1), (4, 100, 0)):
            csv = feed.u.render(
                (
                    "demo",
                    "04524",
                    rev,
                    {"A": [price, 0, 0, 1, held], "B": [price, 0, 0, 1, held]},
                )
            )
            current = feed.publish(current, csv, rev * 100, rev * 100 + 100)
            if rev == 1:
                prefs = [
                    {"sku": "A", "mode": "continuous", "cap": 101},
                    {"sku": "B", "mode": "skip", "cap": 101},
                ]
                recorder.apply(
                    self.db,
                    "join",
                    packet=current,
                    head=feed.marker(current),
                    prefs=prefs,
                    consent=True,
                    now=101,
                )
        self.packet.write_bytes(current)
        self.head.write_bytes(feed.marker(current))
        self.hold = {"state": "hold", "items": []}
        self.ready = {
            "state": "ready",
            "items": [{"sku": "B", "revision": 4, "total": 100}],
        }

    def check(self):
        return recorder.apply(
            self.db,
            "check",
            packet=self.packet.read_bytes(),
            head=self.head.read_bytes(),
            now=410,
        )

    def pull(self, t=420):
        with patch.object(recorder, "clock", return_value=t):
            return mcp.read_resource(*self.paths)

    def test_no_implicit_commit(self):
        original = self.db.read_bytes()
        self.assertEqual(self.pull(), self.hold)
        self.assertEqual(original, self.db.read_bytes())
        self.assertEqual(len(self.check()["items"]), 1)
        current = self.db.read_bytes()
        self.assertEqual(self.pull(), self.ready)
        self.assertEqual(self.pull(), self.ready)
        self.assertEqual(current, self.db.read_bytes())
        recorder.apply(self.db, "revoke", sku="B", now=421)
        self.assertEqual(self.pull(422), {"state": "ready", "items": []})

    def test_expiry_and_clock_go_back(self):
        self.check()
        for moment in (399, 409, 500, 501):
            self.assertEqual(self.pull(moment), self.hold)
        for moment in (410, 499):
            self.assertEqual(self.pull(moment), self.ready)
        for pair in ([499, 500], [451, 450]):
            with patch.object(recorder, "clock", side_effect=pair):
                self.assertEqual(mcp.read_resource(*self.paths), self.hold)

    def test_changed_packet_during_read(self):
        self.check()
        current = self.packet.read_bytes()
        with patch.object(feed, "read", side_effect=[current, current + b" "]):
            self.assertEqual(self.pull(), self.hold)
        self.head.write_bytes(b"{}")
        self.assertEqual(self.pull(), self.hold)
        self.head.write_bytes(feed.marker(current))
        self.assertEqual(self.pull(), self.ready)
        self.packet.write_bytes(current[:52])
        self.assertEqual(self.pull(), self.hold)

    def test_read_only_path(self):
        self.check()
        self.db.chmod(0o644)
        self.assertEqual(self.pull(), self.hold)
        self.db.chmod(0o600)
        link = self.db.with_name("copy.db")
        link.symlink_to(self.db)
        with patch.object(recorder, "clock", return_value=420):
            self.assertEqual(mcp.read_resource(link, self.packet, self.head), self.hold)
            missing = link.with_name("missing")
            self.assertEqual(
                mcp.read_resource(missing, self.packet, self.head), self.hold
            )
            self.assertFalse(missing.exists())

    def test_rpc_exports_only_minimal_fields(self):
        self.check()

        def request(method, params=None):
            body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
            with patch.object(recorder, "clock", return_value=420):
                return mcp.rpc(self.paths, body)

        self.assertEqual(
            request("initialize")["result"]["capabilities"], {"resources": {}}
        )
        self.assertEqual(
            request("resources/list")["result"]["resources"][0]["uri"], mcp.URI
        )
        for method in (
            "tools/list",
            "tools/call",
            "accept",
            "revoke",
            "resources/read",
        ):
            self.assertEqual(
                request(method, {"uri": "file:///dev/null"})["error"]["code"], -32601
            )
        result = request("resources/read", {"uri": mcp.URI})["result"]["contents"][0]
        self.assertEqual(json.loads(result["text"]), self.ready)
        self.assertEqual(result["mimeType"], "application/json")
