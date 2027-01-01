"""Check a new, standalone extraction, with no installed npm packages."""

import io
import json
import re
import shutil
import subprocess
import unittest
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tools import dispatch_kit as kit


class DispatchKit(unittest.TestCase):
    def test_clean_copy_and_real_stdin(self):
        data = kit.package()
        self.assertEqual(data, kit.package())
        with zipfile.ZipFile(io.BytesIO(data)) as z, TemporaryDirectory() as temp:
            self.assertIsNone(z.testzip())
            self.assertEqual(len(z.namelist()), 19)
            for name in z.namelist():
                self.assertRegex(
                    name,
                    r"^OfferWatch-Dispatch/(START\.ko\.md|tools/[a-z_]+\.c?js|tests/dispatch(-demo)?\.test\.cjs|examples/dispatch/(offer|observations)\.json)$",
                )
            z.extractall(temp)
            root = Path(temp) / kit.NAME
            self.assertEqual(
                (root / "START.ko.md").read_bytes(),
                (kit.ROOT / "pilot/dispatch.ko.md").read_bytes(),
            )
            node = shutil.which("node")
            self.assertIsNotNone(node)

            def run(script, *args, body=b""):
                return subprocess.run(
                    [node, "tools/" + script + ".cjs", *args],
                    cwd=root,
                    env={},
                    input=body,
                    capture_output=True,
                    timeout=20,
                    check=True,
                ).stdout

            # Run the exact code printed in the standalone guide.
            guide = (root / "START.ko.md").read_text()

            def blocks(language):
                return re.findall(r"~~~" + language + r"\n(.*?)\n~~~", guide, re.DOTALL)

            host, local = blocks("js")
            (config,) = blocks("json")
            program = host + "\nconst config = " + config + "\n" + local
            reply = subprocess.run(
                [node, "-e", program],
                cwd=root,
                env={},
                capture_output=True,
                timeout=20,
                check=True,
            )
            self.assertEqual(
                reply.stdout.decode().splitlines(),
                ["9999", "[ 'reported' ]", "[ 'closed' ]"],
            )
            self.assertFalse(reply.stderr)
            published = run(
                "rung_publish",
                "--allow-local",
                "special",
                "shop",
                "event",
                "1800000000000",
                "1800000060000",
                "examples/dispatch/observations.json",
                "500",
                "--accept-inference",
            )
            self.assertEqual(
                published, (root / "examples/dispatch/offer.json").read_bytes()
            )
            self.assertEqual(
                json.loads(published)[6],
                [
                    [f"P{i + 1}", *v]
                    for i, v in enumerate(
                        [(9700, 10000), (11700, 12000), (9700, 10500), (None, None)]
                    )
                ],
            )
            for budget, n in ((9999, 0), (10000, 32), (12000, 96)):
                result = run(
                    "dispatch_demo",
                    "profile",
                    "--allow-local",
                    "128",
                    str(budget),
                    body=published,
                ).decode()
                self.assertIn(f"확인 후보 {n}개", result)
            self.assertIn("9,999원, 12,000원", run("dispatch_demo").decode())

    def test_public_sources_only(self):
        with (
            TemporaryDirectory() as temp,
            patch.object(kit, "ROOT", Path(temp).resolve()),
        ):
            for name in kit.FILES:
                src = kit.ROOT / name
                src.parent.mkdir(parents=True, exist_ok=True)
                src.write_bytes(b"sample")
            secret = kit.ROOT / "personal-private.txt"
            secret.write_bytes(b"secret")
            with zipfile.ZipFile(io.BytesIO(kit.package())) as z:
                for name in z.namelist():
                    self.assertEqual(z.read(name), b"sample")
            src.unlink()
            src.symlink_to(secret)
            with self.assertRaises(ValueError):
                kit.package()
