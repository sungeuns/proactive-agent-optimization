import copy
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from optional import catch_bridge as audit
from optional import catch_bridge_page as page


class Bridge(unittest.TestCase):
    def test_live_frames(self):
        data = json.loads(audit.run.FILE.read_bytes())
        results = audit.audit(data)
        self.assertEqual(len(results), 26)
        for name, row in results.items():
            for mode in audit.api.MODES:
                left, right = row["html-" + mode], row["json-" + mode]
                for entry in [left, right]:
                    self.assertEqual(entry["blocked"] + entry["wrong"], 0)
                    self.assertLessEqual(entry["sends"], 1)
                    self.assertLessEqual(entry["gap"], 100)
                for k in ["calls", "hit", "shown", "old", "badTiming", "wanted"]:
                    self.assertEqual(left[k], right[k], (name, mode, k))
        for typ in ("html-", "json-"):

            def count(mode, k, typ=typ):
                return sum(results[case][typ + mode][k] for case in audit.run.CASES)

            self.assertEqual(count("episode", "wanted"), 11)
            self.assertEqual(
                [count(m, "hit") for m in audit.api.MODES], [3, 4, 5, 6, 7, 7, 7]
            )
            self.assertEqual(
                [count(m, "old") for m in audit.api.MODES], [2, 3, 4, 5, 0, 0, 6]
            )
            self.assertEqual([count(m, "calls") for m in ("episode", "cart")], [14, 37])
            self.assertEqual(results["stale-id"][typ + "episode"]["shown"], 0)
            self.assertEqual(results["stale-id"][typ + "cart"]["hit"], 1)
            self.assertEqual(results["both-wrong"][typ + "episode"]["old"], 1)
        b = copy.deepcopy(data)
        b["waves"][0]["logs"]["html-price"][0]["bytes"] += 1
        with self.assertRaises(ValueError):
            audit.audit(b)
        b = copy.deepcopy(data)
        b["waves"][0]["frames"] = b["waves"][1]["frames"]
        with self.assertRaises(ValueError):
            audit.audit(b)

    def test_kit(self):
        blob = page.package()
        with ZipFile(io.BytesIO(blob)) as z, tempfile.TemporaryDirectory() as name:
            path = Path(name)
            self.assertIsNone(z.testzip())
            self.assertEqual(len(z.namelist()), 11)
            (path / page.ARCHIVE).write_bytes(blob)

            def run(*args, body=b""):
                return subprocess.check_output(
                    [sys.executable, "-I", "-B", page.ARCHIVE, *args],
                    cwd=path,
                    input=body,
                )

            demo = json.loads(run())
            self.assertEqual(
                demo["actions"],
                [
                    "watching",
                    "repeat",
                    "check",
                    "local_card",
                    "spent",
                    "repeat",
                    "withdrawn",
                    "withdrawn",
                ],
            )
            self.assertFalse(demo["sent"] or demo["orders"])
            self.assertEqual(
                json.loads(run("cafe", "convert", body=run("cafe", "sample"))),
                json.loads(z.read("before.json")),
            )
            z.extractall(path)
            for k in ["before", "after", "later", "woo"]:
                self.assertTrue(
                    json.loads(run("validate", body=z.read(k + ".json")))["valid"]
                )
            trial = json.loads(
                run("compare", "before.json", "after.json", "P1", "100000", "0", "yes")
            )
            self.assertFalse(trial["sent"])
            for mode, decisions in trial["modes"].items():
                expect = (
                    "local_card" if mode in ("episode", "cart", "once") else "repeat"
                )
                for fmt in ("html", "json"):
                    self.assertEqual(decisions[fmt]["result"], expect)
                    raw = run("pack", fmt, mode, body=z.read("after.json"))
                    self.assertEqual(len(raw), decisions[fmt]["bytes"])
                    self.assertEqual(audit.api.decode(raw, fmt, mode)["store"], "shop1")
            seq = [
                ["arm", "before.json", "P1", "100000"],
                ["inspect", "after.json"],
                ["confirm"],
                ["confirm"],
                ["inspect", "later.json"],
                ["cancel"],
                ["inspect", "later.json"],
            ]
            calls = [
                json.loads(
                    run(
                        op,
                        "local.db",
                        *args,
                        body=z.read("quote.json") if op == "confirm" else b"",
                    )
                )["status"]
                for op, *args in seq
            ]
            self.assertEqual(
                calls,
                [
                    "watching",
                    "check",
                    "local_card",
                    "spent",
                    "repeat",
                    "withdrawn",
                    "withdrawn",
                ],
            )
