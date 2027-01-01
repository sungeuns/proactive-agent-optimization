"""Exercise the download from an empty directory with site packages disabled."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZIP_STORED, ZipFile

from optional import catch_renew_fold_kit as kit


def history():
    active = [10, "CL-01", 120000, 95000, 5000, True, 95000, 100, 110]

    def issue(at, end):
        rows = [active[:-1] + [end]]
        return {"v": 1, "at": at, "items": rows, "next": None, "more": False}

    return {
        "store": "shop.example",
        "revisions": [
            [71, issue(100, 110)],
            [72, issue(101, 105)],
            [73, issue(101, 110)],
        ],
        "active": active,
        "now_ms": 101900,
    }


class FoldArchive(TestCase):
    def test_archive_contains_exact_sources_only(self):
        self.assertEqual(kit.OUT.read_bytes(), kit.bundle())
        with ZipFile(kit.OUT) as package:
            self.assertIsNone(package.testzip())
            self.assertEqual(
                package.namelist(),
                [
                    "__main__.py",
                    "docs/__init__.py",
                    "docs/downloads/__init__.py",
                    "docs/downloads/offerwatch_clear.py",
                    "tools/__init__.py",
                    "tools/offerwatch_renew_fold.py",
                ],
            )
            for member in package.infolist():
                self.assertEqual(member.compress_type, ZIP_STORED)
                self.assertEqual(member.date_time, (1980, 1, 1, 0, 0, 0))
                if member.filename.endswith("__init__.py"):
                    self.assertEqual(package.read(member), b"")
                elif member.filename != "__main__.py":
                    self.assertEqual(
                        package.read(member), (kit.ROOT / member.filename).read_bytes()
                    )

    def test_verifier_never_repairs_a_stale_download_silently(self):
        with tempfile.TemporaryDirectory() as name:
            out = Path(name).resolve() / kit.OUT.name
            out.write_bytes(b"stale")
            with patch.object(kit, "OUT", out), patch.object(sys, "argv", ["kit"]):
                with self.assertRaisesRegex(SystemExit, "--write"):
                    kit.main()
                self.assertEqual(out.read_bytes(), b"stale")
                with patch("builtins.print"):
                    sys.argv.append("--write")
                    kit.main()
                    sys.argv.pop()
                    kit.main()
            self.assertEqual(out.read_bytes(), kit.OUT.read_bytes())


class FoldKit(TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.zip = self.folder / kit.OUT.name
        self.zip.write_bytes(kit.OUT.read_bytes())

    def cli(self, mode, payload=b"", *, code=0):
        data = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        response = subprocess.run(
            [sys.executable, "-I", "-B", "-S", self.zip.name, mode],
            cwd=self.folder,
            input=data,
            capture_output=True,
            check=False,
            timeout=10,
        )
        self.assertEqual(response.stderr, b"")
        self.assertEqual(response.returncode, code)
        self.assertEqual(list(self.folder.iterdir()), [self.zip])
        return json.loads(response.stdout)

    def test_demo_distinguishes_withdrawal_shortening_and_no_change(self):
        demo = self.cli("demo")
        self.assertEqual(set(demo), {"restore", "shorten", "same"})
        for key, action, deadline in (
            ("restore", "close", 0),
            ("shorten", "shorten", 105000),
            ("same", "keep", 110000),
        ):
            row = demo[key]
            self.assertEqual(row["last"]["decision"], "keep")
            self.assertEqual(row["latest"]["decision"], "keep")
            self.assertEqual(row["replay"], row["folded"])
            self.assertEqual(row["folded"], {"decision": action, "until_ms": deadline})

    def test_sell_side_packet_and_local_application(self):
        doc = history()
        comparison = self.cli("compare", doc)
        public = {k: doc[k] for k in ("store", "revisions")}
        packet = self.cli("publish", public)
        self.assertEqual(packet, comparison["packet"])
        self.assertEqual(
            packet,
            {
                "store": "shop.example",
                "base": 71,
                "head": 73,
                "at": 101,
                "cuts": [[10, 105]],
            },
        )
        local = {k: doc[k] for k in ("store", "active", "now_ms")}
        local.update(base=71, head=73, packet=packet)
        self.assertEqual(self.cli("apply", local), comparison["replay"])
        self.assertEqual(
            comparison["folded"], {"decision": "shorten", "until_ms": 105000}
        )
        self.assertEqual(
            self.cli("apply", dict(local, now_ms=105000)),
            {"decision": "close", "until_ms": 0},
        )
        self.assertEqual(
            self.cli("apply", dict(local, head=74), code=2),
            {"decision": "close", "until_ms": 0, "error": "invalid_input"},
        )

    def test_reject_partial_history_and_private_fields_in_publish(self):
        doc = history()
        invalid = {"decision": "close", "until_ms": 0, "error": "invalid_input"}
        self.assertEqual(self.cli("publish", doc, code=2), invalid)
        del doc["revisions"][1]
        self.assertEqual(self.cli("compare", doc, code=2), invalid)
        self.assertEqual(self.cli("compare", b'{"private":"secret",', code=2), invalid)
