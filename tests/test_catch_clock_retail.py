import io
import json
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path

from optional import catch_clock_page as page
from optional import catch_clock_retail as d
from optional.catch_clock_audit import audit


class TestClock(unittest.TestCase):
    def test_pin(self):
        obj = d.validate(json.loads(d.OUT.read_bytes()))
        self.assertEqual([obj[k]["total"]["n"] for k in ("base", "repeat")], [76, 26])
        for k, count in (("base", 18488), ("repeat", 2594)):
            data = obj[k]["total"]
            self.assertEqual(data["arms"]["five"]["events"], count)
            self.assertEqual(data["arms"]["all"]["details"]["end"]["hits"], count)
            self.assertEqual(data["arms"]["five"]["details"]["lowerFirst"]["old"], 0)
        obj["repeat"]["series"]["good_new"]["0"]["arms"]["five"]["details"]["end"][
            "hits"
        ] += 2
        with self.assertRaises(ValueError):
            d.validate(obj)

    def test_independent_audit(self):
        obj = [
            ["2026-01-01", [["A", 20, "X", "2026-01-01", "2026-01-02"]]],
            ["2026-01-02", [["A", 20, "X", "2026-01-02", "2026-01-03"]]],
            ["2026-01-03", []],
        ]
        probe = """const c=require("./tools/catch-clock.js");
        console.log(JSON.stringify({...c.evaluate(JSON.parse(process.argv[1]),5),win:0,tie:1,loss:0}));"""
        js = json.loads(
            subprocess.check_output(["node", "-e", probe, json.dumps(obj)], cwd=d.ROOT)
        )
        independent = audit([obj], js)
        self.assertEqual(independent["groups"]["singleExpired"]["end"], 1)
        self.assertEqual(independent["groups"]["singleExpired"]["id"], 0)
        js["details"]["end"]["hits"] = 0
        with self.assertRaises(ValueError):
            audit([obj], js)

    def test_package(self):
        doc, kit = page.render()
        self.assertEqual(doc, page.HTML.read_bytes())
        with (
            zipfile.ZipFile(io.BytesIO(kit)) as z,
            tempfile.TemporaryDirectory() as folder,
        ):
            self.assertEqual(len(z.namelist()), 4)
            self.assertIsNone(z.testzip())
            self.assertIn('id="kit" hidden', z.read("open.html").decode())
            z.extractall(folder)
            cli = ["node", "tools/offerwatch_catch_clock.cjs"]

            def call(*args, body=b""):
                return subprocess.check_output([*cli, *args], cwd=folder, input=body)

            raw = call("sample")
            review = json.loads(call("demo"))
            self.assertEqual(json.loads(call("csv", "1", "equal", body=raw)), review)
            self.assertEqual(
                json.loads(call("csv", "2", "lower", body=raw))["events"], 2
            )
            self.assertFalse(review["sent"] or review["orders"])
            self.assertEqual(
                [x["selected"]["end"][0][0] for x in review["visits"][1:]], list("BCDA")
            )
            self.assertEqual(
                call("demo"), subprocess.check_output(cli + ["demo"], cwd=d.ROOT)
            )
            self.assertIn(
                "A1", (Path(folder) / "tools/offerwatch_catch_clock.cjs").read_text()
            )
            for malformed in [
                raw + raw,
                raw.replace(b",A,", b",<A>,"),
                raw.replace(b"19000", b"-1"),
                raw.replace(b"05-02", b"02-30"),
                raw.replace(b",A,", b",=A,"),
                raw + b"2026-05-05,,,,,\n",
                b"z" * 2000001,
            ]:
                run = subprocess.run(
                    cli + ["csv"],
                    input=malformed,
                    cwd=folder,
                    capture_output=True,
                    check=False,
                )
                self.assertEqual((run.returncode, run.stdout), (2, b""))
                self.assertNotIn(b"<A>", run.stderr)
