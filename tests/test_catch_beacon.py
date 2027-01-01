"""Round-trip the exact deliverable and audit the live screen evidence."""

import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from io import BytesIO
from pathlib import Path

from optional import catch_beacon_page as page

live = page.live


class FreshCheck(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.db = str(self.root / "device.db")
        self.kit = self.root / page.ARCHIVE
        self.kit.write_bytes(page.package())
        with zipfile.ZipFile(self.kit) as archive:
            self.samples = {
                k: json.loads(archive.read(k + ".json"))
                for k in ("policy", "offer", "plan", "head")
            }

    def call(self, *args, raw=b"", ok=0):
        result = subprocess.run(
            [sys.executable, "-I", "-B", str(self.kit), *args],
            cwd=self.root,
            input=raw,
            capture_output=True,
            timeout=10,
            check=False,
        )
        self.assertEqual(result.returncode, ok, result.stderr)
        self.assertEqual(result.stderr, b"")
        return [json.loads(s) for s in result.stdout.splitlines()]

    def test_cold_cli(self):
        (demo,) = self.call("demo")
        self.assertEqual(demo["receipts"], ["confirmed", "spent"])
        self.assertTrue(demo["simulation"])
        self.assertEqual(demo["latest_krw"], 94000)
        self.assertEqual(list(self.root.iterdir()), [self.kit])
        for op, expect in (
            ("start", "watching"),
            ("plan", "check"),
            ("plan", "in_flight"),
            ("status", "watching"),
            ("cancel", "cancelled"),
            ("status", "cancelled"),
        ):
            data = self.samples.get("policy" if op == "start" else op)
            (value,) = self.call(
                op, self.db, raw=json.dumps(data).encode() if data else b""
            )
            self.assertEqual(value["status"], expect)

    def test_stream(self):
        lines = [
            {"op": op, "data": v}
            for op, v in (
                ("start", self.samples["policy"]),
                ("plan", self.samples["plan"]),
                ("status", None),
                ("cancel", None),
                ("status", None),
            )
        ]
        out = self.call(
            "serve",
            self.db,
            raw=b'{"op":"start","op":"status","data":null}\n'
            + b"\n".join(json.dumps(l).encode() for l in lines),
        )
        self.assertEqual(
            [x["status"] for x in out],
            ["hold", "watching", "check", "watching", "cancelled", "cancelled"],
        )
        self.assertEqual(
            self.call("serve", self.db, raw=b" " * 16385, ok=2), [{"status": "hold"}]
        )

    def test_no_authorization_by_default(self):
        self.assertEqual(
            self.call("start", self.db, raw=b"{}", ok=2), [{"status": "hold"}]
        )
        self.assertFalse(Path(self.db).exists())
        self.assertEqual(self.call("status", self.db, ok=2), [{"status": "hold"}])
        self.assertFalse(Path(self.db).exists())
        self.assertEqual(self.call("pay", self.db, ok=2), [{"status": "hold"}])

    def test_mcp_zip(self):
        for name in ("offer", "head"):
            (self.root / (name + ".json")).write_text(json.dumps(self.samples[name]))
        with zipfile.ZipFile(BytesIO(self.kit.read_bytes())) as z:
            script = (
                z.read("MCP.ko.md").split(b"<<'JSON'\n")[1].split(b"\nJSON\n")[0]
                + b"\n"
            )
        rows = self.call("mcp", "head.json", "offer.json", "1", raw=script)
        output = rows[-1]["result"]["structuredContent"]
        self.assertFalse(output["checkout_verified"])
        self.assertEqual(output["estimated_krw"], 99000)
        self.assertNotIn("ow-ledger-a", str(rows))
        self.assertNotIn("consent", str(rows))

    def test_bundle(self):
        self.assertEqual(page.render(self.kit.read_bytes()), page.PAGE.read_bytes())
        with zipfile.ZipFile(self.kit) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(z.read(page.lab.PLUGIN.name), page.lab.PLUGIN.read_bytes())
            self.assertTrue(
                all(
                    (self.root / p).resolve().is_relative_to(self.root)
                    for p in z.namelist()
                )
            )


class Evidence(unittest.TestCase):
    def test_screen_data(self):
        data = live.verify(json.loads(live.FILE.read_bytes()))
        self.assertEqual(data["positions"]["head-campaign"], [1, 6, 13])
        self.assertEqual(data["positions"]["origin-saving"], [1, 8, 10, 11])
        self.assertEqual(data["unknown"], 0)
        self.assertGreaterEqual(data["min_ms"], 3000)

    def test_reject_tampered(self):
        for edit in (
            "head",
            "deadline",
            "cache",
            "cart",
            "receipt",
            "duplicate",
            "count",
            "pixels",
            "order",
        ):
            doc = json.loads(live.FILE.read_bytes())
            row = doc["waves"][0]
            log = row["logs"]["head-campaign"]
            if edit == "head":
                log["calls"][0][-1]["revision"] += 1
            elif edit == "deadline":
                doc["deadline"] = row["start"] + 4999
            elif edit == "cache":
                doc["waves"][1]["cached"]["fee"] = 0
            elif edit == "cart":
                log["calls"][1][-1]["total"] += 1
            elif edit == "receipt":
                log["receipt"][0] += 500
            elif edit == "duplicate":
                log["receipt"][-1] = "confirmed"
            elif edit == "count":
                log["confirmed"] = 2
            elif edit == "pixels":
                row["pixels"] = doc["waves"][1]["pixels"]
            else:
                doc["after"]["orders"] = 1
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                live.verify(doc)

    def test_compare_counts(self):
        data = page.payload()
        for intent, hits in (("campaign", 68), ("saving", 74)):
            cases = data["cases"]
            self.assertEqual(cases["late"]["head"][intent]["hits"], hits)
            self.assertEqual(cases["late"]["origin"][intent]["hits"], hits)
            self.assertEqual(cases["late"]["cached"][intent]["hits"], 8)
            self.assertEqual(cases["shared"]["head"][intent]["hits"], 8)
            self.assertLess(cases["offline"]["head"][intent]["hits"], hits)
