"""Drive the distributed executable via fresh interpreters and both public fixtures."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from optional import catch_renew_feedresume as lab
from optional import catch_renew_feedresume_kit as kit
from tests.test_catch_renew_feedresume_agent import (
    HIGH,
    LOW,
    history,
    quote,
    registration,
)


class Pilot(unittest.TestCase):
    def setUp(self):
        self.work = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.blob = kit.bundle()
        with zipfile.ZipFile(io.BytesIO(self.blob)) as z:
            self.assertEqual(len(z.namelist()), 6)
            self.assertIsNone(z.testzip())
            self.assertTrue(all(Path(n).name == n for n in z.namelist()))
            z.extractall(self.work)

    def call(self, args, raw, code=0):
        if not isinstance(raw, bytes):
            raw = json.dumps(raw).encode()
        proc = subprocess.run(
            [sys.executable, "-I", "-B", "-S", "FeedResume.pyz", *args],
            input=raw,
            capture_output=True,
            timeout=10,
            check=False,
            cwd=self.work,
        )
        self.assertEqual(proc.returncode, code, proc.stderr)
        if code:
            self.assertEqual((proc.stdout, proc.stderr), (b"", b"hold\n"))
        else:
            self.assertEqual(proc.stderr, b"")
        return proc.stdout

    def test_distributed_demo(self):
        self.assertEqual(
            (self.work / "FeedResume.html").read_bytes(),
            kit.source("docs/renew-feedresume.ko.html"),
        )
        self.assertIn(b"](FeedResume.html)", (self.work / "README.ko.md").read_bytes())
        for check in (kit.KIT, kit.ROOT / kit.KIT.name):
            if check.exists():
                self.assertEqual(check.read_bytes(), self.blob)
        raw = (self.work / "demo.json").read_bytes()
        replay = self.call(["demo"], raw)
        self.assertEqual(replay, (self.work / "expected.json").read_bytes())
        self.assertEqual(
            sorted(r["action"] for r in json.loads(replay)),
            ["closed", "new", "new", "recover", "recover", "recover"],
        )
        self.assertEqual(len(list(self.work.iterdir())), 6)

    def test_build_roundtrip_matches_original_shop(self):
        args = ["build", "https://shop.example/demo/", "Demo"]
        raw = (self.work / "store.jsonl").read_bytes()
        self.call(args, raw, 2)
        site = self.call([*args, "--approve-public-history", "--drops"], raw)
        data = lab.frozen()
        with zipfile.ZipFile(io.BytesIO(site)) as z:
            self.assertEqual(len(z.namelist()), 98)
            self.assertIsNone(z.testzip())
            for case in data["trials"]:
                for event in [case["base"], case["first"], *case["middle"]]:
                    if row := event["published"]:
                        self.assertEqual(
                            z.read(lab.wire.link(row, "both")), lab.wire.article(row)
                        )
            self.assertEqual(
                z.read("atom.xml"), lab.wire.atom(args[1], data["finish"]["published"])
            )

    def test_enrollment_validated_before_open_followed_by_fresh_calls(self):
        path = "trial.db"
        self.call(
            ["enroll", path],
            registration(history(HIGH, start=lab.stamp() - 61000)[0]),
            2,
        )
        self.assertFalse((self.work / path).exists())
        high, low, up, again = history(HIGH, LOW, HIGH, LOW, start=lab.stamp() - 5000)

        def invoke(op, value):
            return json.loads(self.call([op, path], value))

        self.assertEqual(invoke("enroll", registration(high))["status"], "registered")
        self.call(["enroll", path], registration(high), 2)
        first = invoke("check", quote(low))
        self.assertEqual(invoke("check", quote(low)), first)
        renewed = invoke("check", quote(again))
        self.assertEqual((first["ticket"]["entry"], renewed["ticket"]["entry"]), (2, 4))
        self.call(["seen", path], first["ticket"], 2)
        self.call(["check", path], quote(up), 2)
        self.assertEqual(invoke("seen", renewed["ticket"])["status"], "seen")
        self.assertEqual(invoke("check", quote(again))["status"], "settled")
        self.assertEqual(invoke("retire", {})["status"], "retired")
        self.call(["check", path], quote(again), 2)
