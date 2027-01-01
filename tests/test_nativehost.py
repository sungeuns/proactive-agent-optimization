"""Offline checks of the isolated OpenClaw trial. No CLI or network is invoked."""

import hashlib
import json
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from optional import nativehost as host
from optional import skill_openclaw


class NativeHost(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(host.OUTPUT.read_bytes())
        host.verify(cls.data)
        cls.trace = cls.data["trace"]

    def test_first_edition_is_preserved_and_only_kit_digest_changed(self):
        first = (host.ROOT / "results/nativehost-first.json").read_bytes()
        self.assertEqual(
            hashlib.sha256(first).hexdigest(),
            "7d7c0887026942c466f4876141550fa3b192c7d541d973fd792429e1fd847d4d",
        )
        earlier = json.loads(first)
        previous_zip = host.ROOT / "results/measured/nativewatch-original.zip"
        self.assertEqual(
            earlier["kit"], hashlib.sha256(previous_zip.read_bytes()).hexdigest()
        )
        self.assertNotEqual(earlier["kit"], self.data["kit"])
        self.assertEqual(
            json.dumps(earlier | {"kit": self.data["kit"]}, sort_keys=True),
            json.dumps(self.data, sort_keys=True),
        )

    def test_plugin_contract(self):
        path = host.ROOT / "optional/nativehost"
        package = json.loads((path / "package.json").read_bytes())
        manifest = json.loads((path / "openclaw.plugin.json").read_bytes())
        self.assertTrue(manifest["activation"]["onStartup"])
        self.assertEqual(manifest["id"], host.ID)
        self.assertEqual(package["openclaw"]["extensions"], ["./index.mjs"])
        self.assertEqual(
            package["peerDependencies"], {"openclaw": self.data["openclaw"]}
        )
        self.assertEqual(self.data["unauthenticated"], 401)
        self.assertEqual(self.data["invalid"], 400)

    def test_only_temporary_state_and_narrow_read_only_bindings(self):
        with TemporaryDirectory() as path:
            root = Path(path).resolve()
            for name in ("node", "openclaw", "bwrap"):
                (root / name).touch()
            (root / "package.json").write_text(
                json.dumps({"name": "openclaw", "version": skill_openclaw.VERSION})
            )
            with patch.object(
                skill_openclaw, "installed", side_effect=lambda name: root / name
            ):
                cmd = host.sandbox(smoke=True)
        self.assertNotIn(host.ROOT, cmd)
        self.assertNotIn("--bind", cmd)
        for key in (
            "--unshare-net",
            "--unshare-pid",
            "--unshare-ipc",
            "--clearenv",
            "--die-with-parent",
        ):
            self.assertIn(key, cmd)
        env = {cmd[i + 1]: cmd[i + 2] for i, key in enumerate(cmd) if key == "--setenv"}
        self.assertEqual(env["HOME"], "/tmp/home")
        self.assertEqual(env["OPENCLAW_CONFIG_PATH"], "/tmp/config.json")
        self.assertEqual(env["OPENCLAW_STATE_DIR"], "/tmp/state")
        self.assertEqual(env["OPENCLAW_SKIP_CHANNELS"], "1")
        mounts = {cmd[i + 2] for i, key in enumerate(cmd) if key == "--ro-bind"}
        self.assertEqual(
            mounts,
            {
                "/usr",
                "/lab/node",
                "/lab/node_modules/openclaw",
                "/lab/test.py",
                *("/lab/plugin/" + key for key in host.PLUGIN),
            },
        )

    def test_duplicate_and_automatic_checks(self):
        checks = [row[0] for row in self.trace if row[1:3] == ["tick", "checked"]]
        self.assertEqual(checks, list("adefgc"))
        self.assertEqual(
            [r[2] for r in self.trace if r[:2] == ["a", "notice"]],
            ["moved", "unchanged"],
        )
        found = [k for k, v in self.data["calls"] if v.get("candidates")]
        self.assertEqual(found, ["a:take", "e:take", "c:take"])

    def test_pending_job_survives_but_uncollected_candidate_is_lost(self):
        self.assertIn(["stop", True, ["d"]], self.trace)
        self.assertIn(["start", 1, ["c"]], self.trace)
        self.assertIn(["d", "tick", "done", 2, 1, 0], self.trace)
        self.assertIn(["c", "tick", "checked", 2, 1, 1], self.trace)

    def test_withdrawal_prevents_delivery_and_additional_checks(self):
        self.assertEqual(
            [r[2] for r in self.trace if r[:2] == ["b", "tick"]], ["revoked"]
        )
        self.assertNotIn(["b", "tick", "checked", 2, 1, 1], self.trace)
        self.assertIn(["a", "tick", "revoked", 0, 0, 0], self.trace)

    def test_recover_verified_once_then_recheck_withdrawal_and_deadline(self):
        self.assertEqual(self.data["saved"], ["verified-e", "verified-f", "verified-g"])
        self.assertEqual(self.data["between"]["state"], "stopped")
        self.assertEqual(self.data["left"], [])
        self.assertEqual(
            [row for row in self.trace if row[1] == "collect"],
            [
                ["e", "collect", "done", 1900000008000, 1900000016000, True],
                ["f", "collect", "revoked", 1900000008000, 1900000016000, False],
                ["g", "collect", "done", 1900000016000, 1900000016000, False],
            ],
        )
        for watch, eligible in zip("efg", [1, 0, 0], strict=True):
            with self.subTest(watch=watch):
                self.assertEqual(
                    [
                        len(r["candidates"])
                        for key, r in self.data["calls"]
                        if key == watch + ":take"
                    ],
                    [eligible, 0],
                )

    def test_reject_mutated_evidence(self):
        for path, key, value in (
            ((), "unauthenticated", 200),
            ((), "interfaces", ["lo", "eth0"]),
            (("trace", 0), 1, True),
            (("calls", 0, 1), "candidates", [{"total": 100000}]),
            (("trace", -1), 1, False),
            (("plugin",), "index.mjs", "0" * 64),
            ((), "kit", "0" * 64),
            ((), "left", ["verified-f"]),
        ):
            with self.subTest(key=key, path=path):
                data = deepcopy(self.data)
                node = data
                for part in path:
                    node = node[part]
                node[key] = value
                with self.assertRaises(ValueError):
                    host.verify(data)
