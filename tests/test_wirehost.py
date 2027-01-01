"""Offline tests of the typed callback bridge. No Gateway installation is needed."""

import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from optional import skill_openclaw
from optional import wirehost as wire


def reply(**extras):
    return {"state": "ready", "alerts": 0, "next": None, "hide": None} | extras


class WireHost(unittest.TestCase):
    def test_project_only_deadlines_and_status(self):
        data = reply(next=1900000000000, hide=1900000003000, alerts=1)
        self.assertEqual(wire.project(data | {"extra": {"text": "unrelated"}}), data)
        for key, value in (
            ("state", "x\ny"),
            ("alerts", True),
            ("alerts", []),
            ("alerts", 2),
            ("next", "today"),
            ("next", 2**53),
            ("hide", False),
            ("hide", -1),
        ):
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                wire.project(data | {key: value})

    def test_unauthorized_or_untyped_calls_rejected(self):
        def unused(label, action):
            self.fail(f"Unexpected {label} {action}")

        broker = wire.Broker(unused)
        for label, action in (
            ("unknown-7", "begin"),
            ("a", "tick"),
            ("a", "display"),
            ("a", "run"),
            ("", "notice"),
            ("../", "begin"),
            ("a:b", "stop"),
            ("가", "notice"),
            ("a" * 129, "stop"),
            (1, "begin"),
            ("a", {}),
        ):
            with (
                self.subTest(label=label, action=action),
                self.assertRaises(ValueError),
            ):
                broker.call(label, action)
        with self.assertRaises(ValueError):
            wire.valid("watch", "display", wire.ACTIONS)

    def test_two_ticks_and_separate_one_use_display(self):
        calls = []

        def callback(label, action):
            calls.append(action)
            if action == "display":
                return {"next": 1900000010000, "unexpected": True}
            when = 1900000000000 if len(calls) < 3 else None
            return reply(next=when, alerts=int(len(calls) == 3))

        broker = wire.Broker(callback)
        broker.allowed["a", "begin"] += 1
        broker.call("a", "begin")
        broker.call("a", "tick")
        with self.assertRaises(ValueError):
            broker.call("a", "display")
        broker.call("a", "tick")
        self.assertEqual(broker.call("a", "display"), {})
        for action in ("display", "tick"):
            with self.assertRaises(ValueError):
                broker.call("a", action)
        self.assertEqual(calls, ["begin", "tick", "tick", "display"])

    def test_stop_and_cancel_clear_previously_allowed_tick(self):
        for command in ("stop", "notice"):

            def callback(label, action):
                return reply(next=None if action == "notice" else 1900000000000)

            broker = wire.Broker(callback)
            for action in ("begin", command):
                broker.allowed["a", action] += 1
                broker.call("a", action)
            with self.assertRaises(ValueError):
                broker.call("a", "tick")

    def test_frame_limits_and_private_fields(self):
        # The live commands exercise AF_UNIX. The offline suite also runs on hosts
        # where even a private socket bind is unavailable.
        with (
            tempfile.TemporaryDirectory() as temp,
            patch.object(wire, "Server") as server,
        ):
            path = Path(temp) / "local"
            path.touch()
            broker = wire.Broker(lambda label, action: reply(secret="NOT-SHARED"))
            broker.allowed["a", "begin"] += 1
            with wire.listen(path, broker.call):
                handler = server.call_args.args[1]

                def receive(packet):
                    request = handler.__new__(handler)
                    request.connection = Mock()
                    request.rfile = io.BytesIO(packet)
                    request.wfile = io.BytesIO()
                    request.handle()
                    return json.loads(request.wfile.getvalue())

                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                self.assertEqual(receive(b'["a","begin"]\n'), reply())
                self.assertIsNone(receive(b'["a","begin"]\n'))
                for packet in (b'{"a":"tick"}\n', b'["a","tick",1]\n', b"a" * 1025):
                    self.assertIsNone(receive(packet))

    def test_gateway_manifest_and_single_temporary_writable_folder(self):
        with tempfile.TemporaryDirectory() as base:
            root = Path(base).resolve()
            folder = root / "sockets"
            folder.mkdir(mode=0o700)
            for name in ("node", "openclaw", "bwrap"):
                (root / name).touch()
            (root / "package.json").write_text(
                json.dumps({"name": "openclaw", "version": skill_openclaw.VERSION})
            )
            with patch.object(
                skill_openclaw, "installed", side_effect=lambda name: root / name
            ):
                cmd = wire.sandbox(folder)
                folder.chmod(0o755)
                with self.assertRaises(ValueError):
                    wire.sandbox(folder)
        self.assertEqual(cmd.count("--bind"), 1)
        i = cmd.index("--bind")
        self.assertEqual(cmd[i + 1 : i + 3], [folder, "/wire"])
        self.assertNotIn(wire.ROOT, cmd)
        for item in (
            "--unshare-net",
            "--unshare-pid",
            "--unshare-ipc",
            "--clearenv",
            "--die-with-parent",
        ):
            self.assertIn(item, cmd)
        env = {cmd[i + 1]: cmd[i + 2] for i, key in enumerate(cmd) if key == "--setenv"}
        self.assertEqual(env["HOME"], "/tmp/home")
        self.assertEqual(env["OPENCLAW_CONFIG_PATH"], "/tmp/config.json")
        self.assertEqual(env["OPENCLAW_STATE_DIR"], "/tmp/state")
        self.assertEqual(env["OPENCLAW_SKIP_CHANNELS"], "1")
        manifest = json.loads(
            (wire.ROOT / "optional/wirehost/openclaw.plugin.json").read_bytes()
        )
        self.assertEqual(manifest["id"], wire.ID)
        self.assertTrue(manifest["activation"]["onStartup"])
