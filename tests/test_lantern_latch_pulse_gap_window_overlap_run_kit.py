"""Exercise the portable payloads independently of the dashboard and development tree."""

import io
import json
import re
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from optional import lantern_latch_pulse_gap_window_overlap_run_kit as kit


class PortableRun(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = kit.build()

    def test_reproducible_and_isolated(self):
        kit.verify(self.raw)
        with zipfile.ZipFile(io.BytesIO(self.raw)) as z:
            expected = {
                "START.ko.md",
                "run.py",
                "demo.py",
                *(
                    f"private/{mode}-{policy}.json"
                    for mode in ("html", "json", "run")
                    for policy in ("opening", "wait")
                ),
                *(f"seller/{case}/{i}.json" for case in kit.CASES for i in (1, 2, 4)),
                *(
                    f"public/{case}/{i}.{ext}"
                    for case in kit.CASES
                    for i in (1, 2, 4)
                    for ext in ("html", "json", "run.json")
                ),
            }
            self.assertEqual(sorted(expected), z.namelist())
            self.assertEqual(len(expected), 57)
            for member in z.infolist():
                self.assertEqual(member.external_attr >> 16, 0o100600)
                self.assertEqual(member.date_time, (1980, 1, 1, 0, 0, 0))
            self.assertEqual(z.read("run.py"), kit.BASE.with_suffix(".py").read_bytes())
        with self.assertRaises(ValueError):
            kit.verify(self.raw + b"x")

    def test_publication_shows_only_disclosed_values(self):
        with zipfile.ZipFile(io.BytesIO(self.raw)) as z:
            for case in kit.CASES:
                late = case.startswith("late-")
                first = None if late else 99000
                second = 120000 if case.endswith("-direct") else 99000
                book = [first, second, 101000, 99000]
                for i in (1, 2, 4):
                    calendar = [1700000100 + 100 * j for j in range(i)]
                    packet = json.loads(z.read(f"seller/{case}/{i}.json"))
                    self.assertEqual([at for at, _ in packet], calendar)
                    self.assertEqual([rows.get("BOOK") for _, rows in packet], book[:i])
                    self.assertEqual([rows["PEN"] for _, rows in packet], [88000] * i)
                    prefix = f"public/{case}/{i}"
                    current = json.loads(z.read(prefix + ".json"))
                    history = json.loads(z.read(prefix + ".run.json"))
                    html = z.read(prefix + ".html").decode()
                    self.assertEqual(
                        current,
                        [
                            "OfferWatch-Now-1",
                            "Trial",
                            calendar[-1],
                            [[k, v] for k, v in sorted(packet[-1][1].items())],
                        ],
                    )
                    self.assertEqual(
                        history[:3], ["OfferWatch-Run-1", "Trial", calendar]
                    )
                    self.assertEqual(dict(history[3])["PEN"], [88000] * i)
                    self.assertEqual(
                        dict(history[3]).get("BOOK", []),
                        [p for p in book[:i] if p is not None],
                    )
                    self.assertIn(f"관측 초 {calendar[-1]}", html)
                    self.assertNotIn("101,000", html)
                    self.assertEqual(
                        [
                            (sku, int(cost.replace(",", "")))
                            for sku, cost in re.findall(
                                r"<td>(\w+)</td><td>([\d,]+)</td>", html
                            )
                        ],
                        sorted(packet[-1][1].items()),
                    )
                    for ext in ("json", "html", "run.json"):
                        raw = z.read(prefix + "." + ext)
                        for marker in (b"wait", b"stop", b"cap", b"1700080000"):
                            self.assertNotIn(marker, raw)

    def test_all_guide_commands_after_unpack(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            zipfile.ZipFile(io.BytesIO(self.raw)) as z,
        ):
            z.extractall(tmp)
            root = Path(tmp).resolve()
            guide = z.read("START.ko.md").decode()
            commands = re.findall(r"```sh\n(.*?)\n```", guide, re.DOTALL)
            self.assertEqual(len(commands), 5)
            self.assertEqual(
                json.loads(re.search(r"```json\n(.*?)\n```", guide, re.DOTALL)[1]),
                kit.EXPECTED,
            )

            def invoke(line):
                left, _, target = line.partition(" > ")
                cmd, _, source = left.partition(" < ")
                argv = cmd.split()
                self.assertEqual(argv[:4], ["python3", "-I", "-B", "-S"])
                self.assertIn(argv[4], {"demo.py", "run.py"})
                proc = subprocess.run(
                    [sys.executable, *argv[1:]],
                    input=z.read(source) if source else b"",
                    cwd=root,
                    capture_output=True,
                    check=True,
                    timeout=15,
                )
                self.assertEqual(proc.stderr, b"")
                if target:
                    suffix = target.removeprefix("public/rebuilt.")
                    self.assertIn(suffix, ["html", "json", "run.json"])
                    self.assertEqual(
                        proc.stdout, z.read(f"public/late-hidden/4.{suffix}")
                    )
                    return None
                self.assertTrue(proc.stdout.endswith(b"\n"))
                return json.loads(proc.stdout)

            self.assertEqual(invoke(commands[0]), kit.EXPECTED)
            self.assertFalse(list(root.rglob("*.db")))
            for line in commands[1].splitlines():
                self.assertIsNone(invoke(line))
            logs = [
                [invoke(line) for line in block.splitlines()] for block in commands[2:]
            ]
            self.assertEqual(
                [[item["status"] for item in log] for log in logs],
                [
                    ["waiting", "started", "review", "replay"],
                    ["waiting", "started", "empty"],
                    ["waiting", "withdrawn", "withdrawn", "withdrawn"],
                ],
            )
            for block in logs:
                for entry in block:
                    for key in ("sent", "scheduled", "may_display"):
                        self.assertIs(entry[key], False)
            self.assertEqual(logs[0][2]["total"], 99000)
            self.assertEqual(logs[0][2]["observed"], 1700000400)
            self.assertEqual(logs[0][2]["over_at"], 1700000300)
            self.assertEqual(
                sorted(p.name for p in root.rglob("*.db")),
                ["current.db", "stopped.db", "watch.db"],
            )

    def test_cli_blocks_edited_input_before_first_observation(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            zipfile.ZipFile(io.BytesIO(self.raw)) as z,
        ):
            z.extractall(tmp)
            proc = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    "-B",
                    "-S",
                    "run.py",
                    "init",
                    "private/x.db",
                    "private/json-wait.json",
                    "1700000100",
                    "1700000100",
                ],
                cwd=tmp,
                input=z.read("public/open-hidden/1.json") + b"\n",
                capture_output=True,
                check=False,
                timeout=15,
            )
            self.assertEqual(
                (proc.returncode, proc.stdout, proc.stderr), (2, b"", b"hold\n")
            )
            self.assertFalse((Path(tmp) / "private/x.db").exists())
