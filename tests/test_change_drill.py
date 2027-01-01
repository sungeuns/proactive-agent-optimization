"""A real local agent must match the independent event-by-event drill oracle."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from optional.drill_agent import play
from optional.woo.start_reader import Announcement
from tools import change_drill as drill
from tools.notice_changes import decode, page, tag
from tools.sale_times import Invalid


class Drill(unittest.TestCase):
    def test_packet_and_run(self):
        packet = drill.packet()
        self.assertEqual(packet, drill.packet())
        with zipfile.ZipFile(io.BytesIO(packet)) as z:
            self.assertEqual(
                z.namelist(), ["drill.json", "example.json", "reference.json"]
            )
            self.assertIsNone(z.testzip())
            dataset = json.loads(z.read("drill.json"))
            expected = json.loads(z.read("reference.json"))
            self.assertEqual(play(dataset), expected)
            result = drill.assess(z.read("reference.json"))
            self.assertEqual(result, {"steps": 96, "correct": 96, "issues": []})
            naive = drill.assess(z.read("example.json"))
            self.assertEqual(naive["correct"], 72)
            self.assertEqual(
                sum(r["error"] == "unexpected" for r in naive["issues"]), 12
            )
            self.assertEqual(expected["lost.html"], [drill.A] * 3 + [None])
            self.assertEqual(
                expected["changed_again.offer"], [drill.A, drill.B, drill.C, drill.C]
            )

    def test_visible_copy(self):
        for start in (None, drill.A, drill.B, drill.C):
            texts = []
            for typed in (False, True):
                doc = page("Q", start, typed)
                reader = Announcement()
                reader.feed(doc)
                reader.close()
                texts.append("".join(reader.text))
                self.assertEqual(decode(doc, "Q", typed), start)
                with self.assertRaises(Invalid):
                    decode(doc, "Q-2", typed)
                with self.assertRaises(Invalid):
                    decode(doc + "<p>Another price</p>", "Q", typed)
            self.assertEqual(*texts)
        altered = page("Q", drill.A, True).replace(drill.A, drill.C, 1)
        for typed in (False, True):
            with self.assertRaises(Invalid):
                decode(altered, "Q", typed)
        self.assertNotEqual(tag(page("Q", drill.A)), tag(page("Q", drill.C)))

    def test_fail_closed(self):
        with self.assertRaises(Invalid):
            drill.assess(b'{"early.html":[],' + drill.encode(drill.expected())[1:])
        for override in (
            [],
            {"other": []},
            drill.expected() | {"late.offer": ["private"] * 4},
            drill.expected() | {"early.html": [False] * 4},
        ):
            with self.assertRaises(Invalid):
                drill.assess(drill.encode(override))
        dataset = drill.challenge()
        dataset["cases"][0]["events"][0]["html"] += " "
        with self.assertRaises(ValueError):
            play(dataset)

    def test_command_is_offline_and_does_not_overwrite(self):
        cmd = [sys.executable, "-B", "-m", "tools.change_drill"]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "test.zip"
            subprocess.run([*cmd, "--make", path], check=True)
            self.assertEqual(path.read_bytes(), drill.packet())
            proc = subprocess.run(
                [*cmd, "--make", path], capture_output=True, check=False
            )
            self.assertEqual(proc.returncode, 2)
            for payload, code in (
                (drill.encode(drill.expected()), 0),
                (drill.encode(drill.baseline()), 1),
                (b'{"hidden":1}', 2),
            ):
                out = path.with_suffix(".json")
                out.write_bytes(payload)
                result = subprocess.run(
                    [*cmd, "--score", out], capture_output=True, check=False
                )
                self.assertEqual(result.returncode, code)
                self.assertNotIn(b"hidden", result.stdout + result.stderr)
                self.assertEqual(out.read_bytes(), payload)
