"""Exercise the consumer surface through a fresh standalone ZIP and process per call."""

import json
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from tools import ack_kit


def wire(obj):
    return (json.dumps(obj, separators=(",", ":")) + "\n").encode()


def now():
    return time.time_ns() // 1_000_000


class AckCLI(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.zip = self.root / "ack.zip"
        self.zip.write_bytes(ack_kit.package())
        self.sender = self.root / "sender"
        self.inbox = self.root / "inbox"
        self.policy = {
            "origin": "https://offerwatch.invalid",
            "product": [11, "LEAD-B"],
            "until": now() // 1000 + 300,
            "interval": 3600,
            "attempts": 2,
        }

    def cli(self, *args, data=b"", reject=False):
        reply = subprocess.run(
            [sys.executable, "-IB", self.zip, *args],
            cwd=self.root,
            env={"HOME": str(self.root), "TMPDIR": str(self.root)},
            input=data,
            capture_output=True,
            check=False,
            timeout=8,
        )
        self.assertEqual(reply.returncode, 2 if reject else 0, reply.stderr)
        self.assertNotIn(b"Traceback", reply.stderr)
        self.assertNotIn(b"private-secret", reply.stdout + reply.stderr)
        if reject:
            self.assertEqual(reply.stdout, b"")
        else:
            self.assertEqual(reply.stderr, b"")
        return reply.stdout

    def start(self, folder):
        role = folder.name
        answer = self.cli("start", folder, "--" + role, data=wire(self.policy))
        self.assertEqual(answer, wire({"active": role}))

    def event(self, **overrides):
        t = now()
        return {
            "origin": self.policy["origin"],
            "product": self.policy["product"],
            "ready": t,
            "expires": t + 59000,
        } | overrides

    def send(self, event):
        self.assertEqual(self.cli("queue", self.sender, data=wire(event)), b"")
        packet = self.cli("next", self.sender)
        body = json.loads(packet)
        self.assertEqual(set(body), {"event", "tag"})
        self.assertEqual(body["event"], event)
        self.assertRegex(body["tag"], r"^[a-f0-9]{32}$")
        return packet

    def test_start_rejects_missing_conflicting_and_abbreviated_roles(self):
        for flags in ([], ["--sender", "--inbox"], ["--send"], ["--inbox", "--twice"]):
            self.cli("start", self.inbox, *flags, data=wire(self.policy), reject=True)
            self.assertFalse(self.inbox.exists())
        for bad in (
            {"until": now() // 1000 - 1},
            {"attempts": 6},
            {"interval": 1},
            {"item": "private-secret"},
        ):
            self.cli(
                "start",
                self.inbox,
                "--inbox",
                data=wire(self.policy | bad),
                reject=True,
            )
            self.assertFalse(self.inbox.exists())

    def test_real_receipt_minimum_fields_and_repeat(self):
        self.start(self.sender)
        self.start(self.inbox)
        for fields in ({"total": 100000}, {}):
            event = self.event(**fields)
            raw = self.send(event)
            stored = self.cli("store", self.inbox, data=raw)
            self.assertEqual(len(stored), 46)
            self.assertEqual(stored, wire({"stored": json.loads(raw)["tag"]}))
            self.assertEqual(self.cli("store", self.inbox, data=raw), stored)
            self.assertEqual(self.cli("ack", self.sender, data=stored), b"")
            self.assertEqual(self.cli("read", self.inbox), wire(event))
            self.assertEqual(self.cli("read", self.inbox), wire(event))
            self.cli("queue", self.sender, data=wire(event))
            self.assertEqual(self.cli("next", self.sender), b"")

    def test_stale_or_embellished_receipts_do_not_settle_new_packet(self):
        self.start(self.sender)
        first = self.send(self.event())
        active = self.send(self.event(total=100000))
        tag = json.loads(active)["tag"]
        for obj in (
            {"stored": json.loads(first)["tag"]},
            {"stored": tag, "seen": True},
            {"ack": tag},
        ):
            self.cli("ack", self.sender, data=wire(obj), reject=True)
        state = self.sender / "watch.json"
        self.assertFalse(json.loads(state.read_bytes())["settled"])
        self.cli("ack", self.sender, data=wire({"stored": tag}))
        self.assertTrue(json.loads(state.read_bytes())["settled"])

    def test_packet_scope_expiry_and_private_fields_rejected(self):
        self.start(self.inbox)
        t = now()
        base = self.event()
        time.sleep(0.005)  # Make a valid 1 ms observation expire after registration.
        for diff in (
            {"origin": "https://other.invalid"},
            {"product": [11, "LEAD-B0"]},
            {"ready": t + 30000},
            {"expires": base["ready"] + 90001},
            {"total": False},
            {"expires": base["ready"] + 1},
            {"token": "private-secret"},
        ):
            packet = {"event": base | diff, "tag": "a" * 32}
            self.cli("store", self.inbox, data=wire(packet), reject=True)
        self.assertEqual(self.cli("read", self.inbox), b"")

    def test_pre_registration_and_wrong_roles(self):
        event = self.event(ready=now() - 1000)
        self.start(self.sender)
        self.start(self.inbox)
        self.cli("queue", self.sender, data=wire(event), reject=True)
        self.cli("queue", self.inbox, data=wire(self.event()), reject=True)
        self.cli("read", self.sender, reject=True)
        self.cli("next", self.inbox, reject=True)
        self.cli("start", self.sender, "--inbox", data=wire(self.policy), reject=True)

    def test_one_line_byte_limit_and_duplicate_keys(self):
        self.start(self.inbox)
        raw = wire({"tag": "a" * 32, "event": self.event()})
        exact = raw[:-1].ljust(1023) + b"\n"
        for bad in (
            b"",
            b"\xff\n",
            raw[:-1],
            raw + raw,
            b" " + exact,
            raw[:-2] + b',"tag":"private-secret"}\n',
        ):
            self.cli("store", self.inbox, data=bad, reject=True)
        self.assertEqual(self.cli("read", self.inbox), b"")
        self.assertEqual(
            self.cli("store", self.inbox, data=exact), wire({"stored": "a" * 32})
        )

    def test_real_permissions_hard_link_and_path_alias(self):
        self.start(self.inbox)
        private = self.inbox / "watch.json"
        self.assertEqual(stat.S_IMODE(self.inbox.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(private.stat().st_mode), 0o600)
        alias = self.root / "alias"
        alias.symlink_to(self.inbox, target_is_directory=True)
        self.cli("read", alias, reject=True)
        private.chmod(0o640)
        self.cli("read", self.inbox, reject=True)
        private.chmod(0o600)
        self.inbox.chmod(0o750)
        self.cli("read", self.inbox, reject=True)
        self.inbox.chmod(0o700)
        (self.root / "linked").hardlink_to(private)
        self.cli("read", self.inbox, reject=True)

    def test_reject_dirty_state_and_stop_across_processes(self):
        self.start(self.sender)
        self.start(self.inbox)
        packet = self.send(self.event())
        self.cli("store", self.inbox, data=packet)
        state = self.inbox / "watch.json"
        old = state.read_bytes()
        doc = json.loads(old)
        doc["packet"]["event"]["cap"] = "private-secret"
        state.write_bytes(wire(doc))
        self.cli("read", self.inbox, reject=True)
        state.write_bytes(old)
        for folder in (self.inbox, self.sender):
            self.assertEqual(self.cli("stop", folder), wire({"stopped": True}))
            self.assertEqual(
                json.loads((folder / "watch.json").read_bytes()), {"stopped": True}
            )
        self.cli("read", self.inbox, reject=True)
        self.cli("next", self.sender, reject=True)
        self.cli("store", self.inbox, data=packet, reject=True)

    def test_offline_demo(self):
        demo = json.loads(self.cli("demo"))
        self.assertEqual(
            demo["drop_reply"], {"sent": 6, "receipts": 6, "read_versions": 5}
        )
        self.assertEqual(
            demo["offline"], {"sent": 15, "receipts": 0, "read_versions": 0}
        )
