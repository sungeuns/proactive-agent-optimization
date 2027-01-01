"""Extract the field kit and run the public merchant/device boundary as documented."""

import io
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from optional import catch_share_page as ui


class SmallKit(unittest.TestCase):
    def test_generated_page_and_archive(self):
        self.assertEqual(ui.FILE.read_bytes(), ui.render())
        with ZipFile(io.BytesIO(ui.kit())) as z:
            self.assertEqual(len(z.infolist()), 5)
            self.assertIsNone(z.testzip())
            for n in ui.FILES:
                self.assertEqual(
                    z.read(n if n.startswith("tools/") else "START.ko.md"),
                    (ui.ROOT / n).read_bytes(),
                )

    @unittest.skipUnless(
        shutil.which("node") and shutil.which("bash"), "Node and Bash required"
    )
    def test_documented_separate_processes(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            ZipFile(io.BytesIO(ui.kit())) as z,
        ):
            z.extractall(folder)
            root = Path(folder)
            commands = re.findall(
                r"```sh\n(.*?)\n```", z.read("START.ko.md").decode(), re.DOTALL
            )
            self.assertEqual(len(commands), 2)
            trace, again = [
                json.loads(
                    subprocess.check_output(
                        ["bash", "-e", "-c", cmd], cwd=root, timeout=20
                    )
                )
                for cmd in commands
            ]
            for key, action in [("posted", "review"), ("withoutReturn", "repeat")]:
                self.assertEqual(
                    [v["action"] for v in trace[key]], ["review", action, "repeat"]
                )
            self.assertEqual(again["proposal"]["action"], "repeat")

            def data(filename):
                return json.loads((root / (filename + ".json")).read_bytes())

            for file in ("noon", "next"):
                wire = data(file)
                self.assertEqual(set(wire), {"base", "packet"})
                self.assertNotIn("1579", str(wire))
                self.assertNotIn("since", str(wire))
            for f, expected in [("private-first", 178575), ("private-second", 178710)]:
                r = data(f)
                self.assertTrue(r["privateDeviceState"])
                self.assertEqual(r["proposal"]["entered"], expected)
            for argv, payload in [
                (
                    ["check", "178741", "private-watch.json", "private-first.json"],
                    data("next"),
                ),
                (
                    ["check", "178680", "private-watch.json", "private-second.json"],
                    data("noon"),
                ),
                (["publish", "178680"], data("private-watch")),
                (["publish", "178680"], {**data("merchant"), "limit": 1579}),
                (
                    ["check", "178740", "private-watch.json", "merchant.json"],
                    data("next"),
                ),
            ]:
                r = subprocess.run(
                    ["node", "tools/offerwatch_catch_share.cjs", *argv],
                    cwd=root,
                    input=json.dumps(payload).encode(),
                    capture_output=True,
                    timeout=5,
                    check=False,
                )
                self.assertNotEqual(r.returncode, 0)
                self.assertFalse(r.stdout)
                self.assertNotIn(b"1579", r.stderr)
