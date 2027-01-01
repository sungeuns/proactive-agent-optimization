"""Exercise the executable archive, its real CSV handoff and the printed examples."""

import base64
import io
import json
import re
import shlex
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from optional import lantern_latch_pulse_kit as kit


class Kit(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.archive = self.folder / kit.BUNDLE.name
        self.archive.write_bytes(kit.build())
        with zipfile.ZipFile(self.archive) as package:
            self.assertIsNone(package.testzip())
            self.assertTrue(
                all(
                    ".." not in Path(n).parts and not Path(n).is_absolute()
                    for n in package.namelist()
                )
            )
            package.extractall(self.folder)

    def run_tool(self, *args, raw=b"", ok=True, zipped=False):
        root = self.archive.name if zipped else "."
        result = subprocess.run(
            [sys.executable, "-I", "-B", root, *args],
            input=raw,
            check=False,
            cwd=self.folder,
            capture_output=True,
            timeout=8,
        )
        if ok:
            self.assertEqual(result.returncode, 0, result.stderr[:300])
            self.assertFalse(result.stderr)
            return result.stdout
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(result.stdout)
        self.assertNotIn(b"Traceback", result.stderr)
        return result.stderr

    def test_real_download_and_price_replay(self):
        html = kit.PAGE.read_text()
        self.assertEqual(kit.render(kit.build()), html.encode())
        data = re.search(r'const kit="([A-Za-z0-9+/=]+)"', html)[1]
        self.assertEqual(
            base64.b64decode(data, validate=True), self.archive.read_bytes()
        )
        with zipfile.ZipFile(io.BytesIO(kit.build())) as z:
            self.assertEqual(z.read("START.ko.md"), kit.GUIDE.read_bytes())
        self.assertEqual(
            [list(row["work"]) for row in kit.replay()],
            [[], ["BOOK"], ["COFFEE"], ["COFFEE"], ["COFFEE"]],
        )
        demo = json.loads(self.run_tool("demo", zipped=True))
        self.assertFalse(demo["sent"] or demo["may_display"])
        self.assertEqual(
            demo["recheck"], {"COFFEE": {"origin": 3, "through": 5, "total": 99000}}
        )
        self.assertEqual(demo["retry_before_ack"], demo["recheck"])
        self.assertEqual(demo["retry_after_ack"], {})

    def test_historical_audit_and_local_demonstration(self):
        guide = (self.folder / "START.ko.md").read_text()
        line = next(
            line
            for line in guide.splitlines()
            if line.startswith("python3 -I -B . audit ")
        )
        args = shlex.split(line)[4:]
        for zipped in (True, False):
            sample = json.loads(self.run_tool("local-demo", zipped=zipped))
            self.assertEqual(sample["stored_at"], [1, 2, 3])
            self.assertEqual(sample["observations"], 40)
            self.assertTrue(sample["ordinary_window_exceeded"])
            self.assertFalse(sample["sent"] or sample["may_display"])
            self.assertEqual(sample["recheck"]["COFFEE"]["origin"], 3)
            report = json.loads(self.run_tool(*args, zipped=zipped))
            self.assertEqual(
                report,
                {
                    "observations": 5,
                    "after": 1,
                    "limit": 8,
                    "starts": {"COFFEE": 3},
                    "current_only": [],
                    "unknown": [],
                    "may_display": False,
                    "sent": False,
                },
            )
            self.run_tool(*args, *args[-1:], ok=False, zipped=zipped)
            self.run_tool(*args, "absent.csv", ok=False, zipped=zipped)
        self.assertEqual(
            (self.folder / "tools/lantern_latch_pulse_woo.php").read_bytes(),
            (kit.ROOT / "tools/lantern_latch_pulse_woo.php").read_bytes(),
        )

    def test_capture_and_resume_across_real_processes(self):
        import time
        from datetime import UTC, datetime

        now = int(time.time())
        rows = []
        for i in range(3):
            raw = (self.folder / f"example/day{i + 1}.csv").read_bytes()
            stamp = datetime.fromtimestamp(now - 6 + i, UTC).isoformat().encode()
            rows.append(re.sub(rb"2026-12-0.T09:00:00[+]09:00", stamp, raw))
        source = ("capture", "source.db", "Cafe")
        device = ("watch.db", "source.db", "Cafe")
        self.assertEqual(
            json.loads(self.run_tool(*source, raw=rows[0]))["status"], "created"
        )
        enrolled = json.loads(
            self.run_tool("start", *device, "example/budgets.json", zipped=True)
        )
        self.assertEqual(enrolled["pending"], {})
        for raw in rows[1:]:
            self.assertEqual(
                json.loads(self.run_tool(*source, raw=raw, zipped=True))["status"],
                "changed",
            )
        self.assertEqual(
            json.loads(self.run_tool(*source, raw=raw))["status"], "duplicate"
        )
        self.run_tool(*source, raw=rows[0], ok=False)
        self.run_tool("resume", *device, "--age", "1", ok=False)
        self.run_tool("resume", *device, "--checks", "0", ok=False)
        self.run_tool("resume", *device, "--seconds", "0", ok=False)
        batch = self.run_tool(
            "resume", *device, "--checks", "2", "--seconds", "1", zipped=True
        )
        first, second = map(json.loads, batch.splitlines())
        self.assertEqual([first["status"], second["status"]], ["updated", "unchanged"])
        self.assertEqual(first["pending"], second["pending"])
        self.assertEqual(
            first["pending"], {"COFFEE": {"origin": 3, "through": 3, "total": 98000}}
        )
        self.assertFalse(first["may_display"] or second["may_display"])
        self.run_tool("withdraw", "watch.db")
        last = json.loads(self.run_tool("resume", *device, "--checks", "3"))
        self.assertEqual(last["status"], "withdrawn")
        self.assertFalse(last["pending"])

    def test_partial_gate_with_repeated_checks_in_both_distributions(self):
        for zipped in (False, True):
            d = json.loads(self.run_tool("cart-demo", zipped=zipped))
            self.assertEqual(d["simulated"], [[["BOOK", 99000]], [["COFFEE", 98000]]])
            self.assertEqual(d["out_of_stock"]["cards"], [["BOOK", 99000, 2]])
            self.assertEqual(d["restocked"]["cards"], [["COFFEE", 98000, 2]])
            self.assertFalse(d["sent"] or d["may_display"])
            for name in ("higher_price", "retry", "last"):
                self.assertFalse(d[name]["cards"])
            self.assertEqual(d["last"]["status"], "empty")
            view = json.loads(self.run_tool("page-demo", zipped=zipped))
            self.assertFalse(view["sent"] or view["may_display"])
            self.assertEqual(view["simulated"], d["simulated"])
            self.assertEqual(view["saved"], {"through": 2, "reserved": 1})
            self.assertEqual(view["retry"]["status"], "replayed")
            self.assertEqual(view["higher_price"]["status"], "held")
            self.assertEqual(view["second"]["cards"], [["COFFEE", 98000, 2]])
        cases = kit.screens()
        self.assertEqual(len(cases), 17)
        self.assertEqual(sum(c["eligible"] for c in cases.values()), 13)
        self.assertEqual(
            [
                sum(len(c["arms"][i]["display"]) for c in cases.values())
                for i in range(4)
            ],
            [8, 8, 13, 13],
        )
        for arm in cases["mixed"]["arms"]:
            self.assertEqual(len(arm["display"]), 1)
            self.assertEqual(arm["display"][0][:2], [1, 98000])

    def test_individual_deadline_files_and_demo(self):
        for zipped in (False, True):
            result = json.loads(self.run_tool("time-demo", zipped=zipped))
            self.assertEqual(result["candidates"], ["BOOK", "COFFEE"])
            self.assertEqual(result["checked"], ["BOOK"])
            self.assertEqual(result["simulated"], [["BOOK", 98000]])
            self.assertFalse(result["sent"] or result["may_display"])
            self.assertEqual(result["retry"], "replayed")
        first, sale = [
            (self.folder / "example" / name).read_bytes()
            for name in ("open.csv", "sale.csv")
        ]
        for export in (first, sale):
            self.run_tool("publish", "timed.db", "Cafe", raw=export)
        packet = json.loads(self.run_tool("ends", "timed.db", raw=sale, zipped=True))
        self.assertEqual(packet["notice"]["head"][0], 2)
        ends = packet["notice"]["ends"]
        self.assertEqual(ends["BOOK"] - ends["COFFEE"], 7 * 3600000)
        self.assertEqual(packet["stamp"], kit.p.digest(packet["notice"]))
        for raw in (first, sale.replace(b"T11:", b"T12:")):
            denial = self.run_tool("ends", "timed.db", raw=raw, zipped=True, ok=False)
            self.assertIn(b"latest original export", denial)
        self.assertEqual(set(packet["notice"]), {"v", "head", "series", "ends"})

    def test_every_guide_example(self):
        guide = (self.folder / "START.ko.md").read_text()
        blocks = re.findall(r"```sh\n(.*?)\n```", guide, re.DOTALL)
        self.assertEqual(len(blocks), 6)
        outputs = []
        for block in blocks:
            rows = []
            for line in block.splitlines():
                if line == "mkdir public":
                    (self.folder / "public").mkdir()
                    continue
                raw = b""
                for step in line.split(" | "):
                    argv = shlex.split(step)
                    self.assertEqual(argv[:3], ["python3", "-I", "-B"])
                    self.assertIn(argv[3], [".", kit.BUNDLE.name])
                    if "<" in argv:
                        self.assertEqual(argv[-2], "<")
                        path = (self.folder / argv[-1]).resolve()
                        self.assertTrue(path.is_relative_to(self.folder))
                        raw = path.read_bytes()
                        argv = argv[:-2]
                    raw = self.run_tool(*argv[4:], raw=raw, zipped=argv[3] != ".")
                rows.append(json.loads(raw))
            outputs.append(rows)
        demo, seller, folder, interval, ack, hybrid = outputs
        self.assertEqual([r["through"] for r in seller], [1, 2, 3, 4, 5])
        self.assertEqual(folder[1]["through"], 1)
        wanted = demo[0]["recheck"]
        for reply in [*folder[2:], interval[-1], hybrid[-1]]:
            self.assertEqual(reply["pending"], wanted)
            self.assertIs(reply["may_display"], False)
        self.assertEqual(
            [r["status"] for r in ack], ["acked", "unchanged", "withdrawn", "withdrawn"]
        )
        self.assertTrue(all(not r["pending"] for r in ack))
        self.assertEqual(hybrid[3]["mode"], "current")
        self.assertEqual(list(hybrid[4]["pending"]), ["BOOK"])
        self.assertEqual(hybrid[5]["mode"], "changes")
        for path in (self.folder / "public").iterdir():
            self.assertNotRegex(
                path.read_text(), r"budget|100000|pending|caps|device|private"
            )
        self.assertEqual((self.folder / "private.db").stat().st_mode & 0o777, 0o600)

    def test_fail_closed_cli_and_repair_publication(self):
        source = (self.folder / "example/day1.csv").read_bytes()
        args = ("publish", "db", "Shop", "--outbox", "public")
        msg = self.run_tool(*args, raw=source, ok=False)
        self.assertIn(b"Seller DB saved", msg)
        folder = self.folder / "public"
        folder.mkdir()
        target = folder / "Shop-1.json"
        target.write_text("existing")
        self.run_tool(*args, raw=source, ok=False)
        self.assertEqual(target.read_text(), "existing")
        target.rename(folder / "collision")
        self.assertEqual(json.loads(self.run_tool(*args, raw=source))["through"], 1)
        self.assertEqual(json.loads(self.run_tool(*args, raw=source))["through"], 1)
        self.assertEqual(
            json.loads(self.run_tool("fetch", "db", "0")),
            json.loads(target.read_bytes()),
        )
        self.run_tool(
            "enroll",
            "user",
            "Shop",
            "example/budgets.json",
            "1",
            raw=target.read_bytes(),
        )
        self.run_tool(
            "advance", "user", "Shop", "2", "1796169600000", raw=b"null", ok=False
        )
        self.run_tool("pull", "user", "public", "2", ok=False)
        self.assertEqual(json.loads(self.run_tool("cursor", "user"))["through"], 1)
