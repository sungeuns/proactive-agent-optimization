"""Recorded OpenClaw restart, isolated invocation and stand-alone inbox protocol."""

import json
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from optional import catch_renew_onecheck_resume as resume
from optional import skill_openclaw


class Recovery(unittest.TestCase):
    def test_after_commit_and_subsequent_removals(self):
        trace = resume.read()["host"]
        self.assertFalse(trace["interrupted"]["delivered"])
        self.assertEqual(trace["interrupted"]["checks"][-1], ["A", "won", 1])
        self.assertEqual(trace["delivered"], ["D", "won", 1])
        self.assertEqual(trace["interrupted"]["code"], 74)
        self.assertEqual(trace["sessions"], 3)
        self.assertEqual(trace["sameEvent"], ["C", "done", 0])
        snapshots = trace["reads"]
        self.assertEqual(len(snapshots), 11)
        self.assertEqual([s["session"] for s in snapshots[:3]], [2, 2, 3])
        self.assertEqual(
            [s["phase"] for s in snapshots if s["state"] == "hold"], ["damaged"]
        )
        self.assertEqual(
            ["".join(i["sku"][3:] for i in s["items"]) for s in snapshots],
            ["ABC", "ABC", "ABC", "BC", "C", "", "", "", "", "D", ""],
        )
        for snapshot in snapshots:
            items = snapshot["items"]
            self.assertEqual(len({i["sku"] for i in items}), len(items))
            self.assertTrue(all(set(i) == {"sku", "event"} for i in items))
        self.assertNotIn("token", json.dumps(trace))
        timing = trace["expiry"]
        self.assertLess(timing["liveEnd"] + 25, timing["deadline"])
        self.assertGreaterEqual(timing["expiredStart"], timing["deadline"])

    def test_reject_wrong_or_leaky_capture(self):
        for path, value in (
            (("sessions",), 2),
            (("interrupted", "delivered"), True),
            (("interrupted", "checks", 3, 1), "rejected"),
            (("reads", 0, "items", 0, "token"), "must-not-leak"),
            (("reads", 1, "items", 1), {"sku": "OW-A", "event": "H7"}),
            (("reads", 2, "session"), 2),
            (("reads", 3, "items", 0, "sku"), "OW-A"),
            (("reads", 4, "items", 0, "sku"), "OW-B"),
            (("reads", 5, "items"), [{"sku": "OW-C", "event": "H9"}]),
            (("reads", 7, "state"), "ready"),
            (("reads", -1, "items"), [{"sku": "OW-D", "event": "H10"}]),
            (("expiry", "liveEnd"), 1775),
            (("expiry", "expiredStart"), 1799),
            (("interfaces",), ["lo", "eth0"]),
            (("sent",), False),
        ):
            doc = resume.read()
            target = doc["host"]
            for key in path[:-1]:
                target = target[key]
            target[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                resume.verify(doc)

    def test_lab_uses_its_own_worker_and_readonly_mounts(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            paths = {
                "openclaw": base / "openclaw" / "openclaw.mjs",
                "node": base / "node",
                "bwrap": base / "bwrap",
            }
            paths["openclaw"].parent.mkdir()
            for path in paths.values():
                path.touch()
            with patch.object(skill_openclaw, "installed", paths.__getitem__):
                cmd = resume.sandbox()
            for flag in (
                "--clearenv",
                "--unshare-net",
                "--unshare-pid",
                "--unshare-ipc",
            ):
                self.assertIn(flag, cmd)
            self.assertNotIn("--bind", cmd)
            mounts = {
                cmd[i + 2]: cmd[i + 1]
                for i, flag in enumerate(cmd)
                if flag == "--ro-bind"
            }
            self.assertEqual(mounts["/lab/worker.cjs"], resume.WORKER)
            for name, path in resume.APPS.items():
                self.assertEqual(mounts["/lab/" + name], path)
            self.assertNotIn("inbox.py", resume.host.APPS)
            self.assertNotEqual(resume.host.WORKER, resume.WORKER)


class Kit(unittest.TestCase):
    def test_standalone_resource_cannot_acknowledge_or_select_another_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            for name, path in resume.APPS.items():
                shutil.copyfile(path, root / name)
            now = time.time_ns() // 1000000
            row = {
                "sku": "OW-A",
                "state": "active",
                "receivedAt": now,
                "until": now + 60000,
                "cost": 25,
                "hint": {"reviewAt": now},
            }
            watch = root / "w.json"
            db = root / "work.db"
            watch.write_text(
                json.dumps({"format": "OfferWatch-Recheck-1", "watches": [row]})
            )

            def run(script, args, requests):
                raw = subprocess.check_output(
                    [sys.executable, "-I", "-B", "-S", script, db, watch, *args],
                    cwd=root,
                    timeout=5,
                    text=True,
                    env={},
                    input="".join(json.dumps(r) + "\n" for r in requests),
                )
                return [json.loads(line) for line in raw.splitlines()]

            key = {"sku": "OW-A", "event": "H7"}
            (claim,) = run(
                "share.py", [], [{**key, "op": "claim", "ttl": 5000, "receivedAt": now}]
            )
            self.assertEqual(claim["state"], "owner")
            (won,) = run(
                "share.py",
                [],
                [
                    {
                        **key,
                        "op": "resolve",
                        "token": claim["token"],
                        "verdict": "accept",
                    }
                ],
            )
            self.assertEqual(won, {"state": "won"})
            before = db.read_bytes(), watch.read_bytes()
            uri = "offerwatch://local/inbox"
            read = {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "resources/read",
                "params": {"uri": uri},
            }
            replies = run(
                "inbox.py",
                ["serve"],
                [
                    read,
                    {
                        **read,
                        "id": 2,
                        "method": "tools/call",
                        "params": {"name": "ack", "arguments": key},
                    },
                    {**read, "id": 3, "params": {"uri": uri, "file": "other.json"}},
                    {**read, "id": 4, "params": {"uri": "offerwatch://local/recheck"}},
                    {**read, "id": 5},
                ],
            )
            self.assertEqual([r["id"] for r in replies], list(range(1, 6)))
            for response in replies[1:4]:
                self.assertEqual(response["error"]["code"], -32601)
            for response in (replies[0], replies[-1]):
                (entry,) = response["result"]["contents"]
                self.assertEqual(entry["uri"], uri)
                self.assertEqual(entry["mimeType"], "application/json")
                self.assertEqual(
                    json.loads(entry["text"]), {"state": "ready", "items": [key]}
                )
            self.assertEqual(before, (db.read_bytes(), watch.read_bytes()))
