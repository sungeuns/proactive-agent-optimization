"""The seller reconnect pilot should also work with just a single copied ZIP."""

import hashlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from optional import catch_renew_reconnect_kit as kit
from tools import offerwatch_renew_calendar as calendar


class ReconnectKit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = kit.package()

    def test_exact_inputs_and_reproducible_layout(self):
        self.assertEqual(kit.package(), self.data)
        with zipfile.ZipFile(io.BytesIO(self.data)) as archive:
            self.assertIsNone(archive.testzip())
            self.assertEqual(
                archive.namelist(),
                sorted(["__main__.py", "tools/__init__.py", *kit.NAMES]),
            )
            self.assertIn("pilot/renew-reconnect.ko.md", kit.NAMES)
            self.assertIn("tools/offerwatch_renew_checkpoint.py", kit.NAMES)
            for name in kit.NAMES:
                self.assertEqual(archive.read(name), (kit.ROOT / name).read_bytes())
            for entry in archive.infolist():
                self.assertEqual(entry.date_time, (2026, 12, 29, 0, 0, 0))
                self.assertEqual(entry.external_attr >> 16, 0o100644)

    def test_isolated_restart_experiment(self):
        result = kit.verify(self.data)
        self.assertEqual(result["bytes"], len(self.data))
        self.assertEqual(result["sha256"], hashlib.sha256(self.data).hexdigest())
        self.assertEqual(result["name"], "OfferWatch-Reconnect.zip")
        report = result["demo"]
        self.assertTrue(report["simulation"])
        self.assertEqual(report["mcp_starts"], 3)
        self.assertEqual(report["before_check"], [])
        self.assertEqual(report["rewrite"], "hold")
        self.assertEqual(report["if_edit_accepted"], [])
        self.assertEqual(report["restored_check"], ["PEN"])
        self.assertEqual((report["orders"], report["sent"]), (0, 0))

    def test_changed_bytes_are_never_executed(self):
        with patch.object(kit.subprocess, "run") as run:
            for bad in (b"", self.data[:-1], self.data + b"extra"):
                with self.assertRaises(ValueError):
                    kit.verify(bad)
            run.assert_not_called()

    def test_local_write_and_repeat(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp).resolve() / "artifacts" / kit.OUT.name
            with patch.object(kit, "OUT", dest):
                kit.write(self.data)
                before = dest.stat()
                self.assertEqual(dest.read_bytes(), self.data)
                kit.write(self.data)
                self.assertEqual(before.st_ino, dest.stat().st_ino)
                self.assertEqual(list(dest.parent.iterdir()), [dest])
                other = dest.with_suffix(".link")
                other.symlink_to(dest)
                with patch.object(kit, "OUT", other), self.assertRaises(ValueError):
                    kit.write(self.data)

    def test_real_cli_stays_bound_to_one_store_and_one_public_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            archive = home / "단독 실행.zip"
            archive.write_bytes(self.data)
            with zipfile.ZipFile(archive) as z:
                raw = z.read("examples/renew-calendar/shift.csv")
            csv = home / "가격.csv"
            csv.write_bytes(raw)
            ledger = home / "private" / "ledger.sqlite"
            ledger.parent.mkdir(mode=0o700)

            def run(mode, store="Demo", *, fail=False, wire=b""):
                result = subprocess.run(
                    [
                        sys.executable,
                        "-I",
                        "-B",
                        "-S",
                        str(archive),
                        mode,
                        store,
                        str(csv),
                        str(ledger),
                    ],
                    cwd=home,
                    input=wire,
                    capture_output=True,
                    check=False,
                    timeout=10,
                )
                self.assertEqual(result.returncode, 2 if fail else 0, result.stderr)
                self.assertEqual(result.stderr, b"hold\n" if fail else b"")
                if fail or mode == "init":
                    self.assertEqual(result.stdout, b"")
                return result.stdout

            run("mcp", fail=True)
            self.assertFalse(ledger.exists())
            run("init")
            run("init", fail=True)
            run("mcp", "Other", fail=True)
            uri = "offerwatch://local/regular-prices"
            messages = [
                {
                    "jsonrpc": "2.0",
                    "method": "initialize",
                    "id": 1,
                    "params": {
                        "protocolVersion": "2025-11-25",
                        "clientInfo": {"name": "offline", "version": "1"},
                        "capabilities": {},
                    },
                },
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                {
                    "jsonrpc": "2.0",
                    "method": "resources/read",
                    "id": 2,
                    "params": {"uri": uri},
                },
            ]
            wire = "".join(json.dumps(row) + "\n" for row in messages).encode()
            hello, answer = map(json.loads, run("mcp", wire=wire).splitlines())
            self.assertEqual(hello["id"], 1)
            self.assertEqual(answer["id"], 2)
            (resource,) = answer["result"]["contents"]
            self.assertEqual(resource["uri"], uri)
            self.assertEqual(resource["text"].encode(), calendar.pack(raw))
            # Editing the first price leaves the public packet unchanged.
            modified = raw.replace(b"95000", b"94000", 1)
            self.assertEqual(calendar.pack(modified), calendar.pack(raw))
            csv.write_bytes(modified)
            run("mcp", wire=wire, fail=True)
