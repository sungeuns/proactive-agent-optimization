"""Public input checks, event stability, and the offline sample reader."""

import copy
import hashlib
import io
import json
import subprocess
import sys
import unittest
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

from optional.woo.updates_pack import REPORT
from tools.update_pack import Invalid, files, fixture, package
from tools.updates_report import SAMPLE
from tools.woo_watch import load


class Package(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = load(SAMPLE)

    def take(self, n):
        return self.data | {"checks": self.data["checks"][:n]}

    def test_stable_changes(self):
        rows = fixture(self.data)
        self.assertEqual([r["price"] for r in rows], [150000, 100000, 100000, 150000])
        self.assertEqual(package(self.take(2)), package(self.take(3), self.take(2)))
        last = {}
        for n in range(1, 6):
            data = self.take(n)
            doc = files(data)
            for name, old in last.items():
                if name.startswith("events/"):
                    self.assertEqual(doc[name], old)
            last = doc
            with zipfile.ZipFile(io.BytesIO(package(data))) as z:
                self.assertIsNone(z.testzip())
                self.assertEqual({f: z.read(f).decode() for f in z.namelist()}, doc)
                self.assertNotIn("test_total", str(doc))
                self.assertNotIn("105000", str(doc))
        xml = ET.fromstring(doc["rss.xml"])
        atom = ET.fromstring(doc["atom.xml"])
        ns = "{http://www.w3.org/2005/Atom}"
        self.assertEqual(len(xml.findall("channel/item")), 4)
        ids = []
        for i, (rss, entry) in enumerate(
            zip(xml.findall("channel/item"), atom.findall(ns + "entry"), strict=True)
        ):
            expected = self.data["root"] + f"events/{4 - i}.html"
            ids.append(expected)
            self.assertEqual(rss.findtext("guid"), expected)
            self.assertEqual(rss.findtext("link"), expected)
            self.assertEqual(entry.findtext(ns + "id"), expected)
            self.assertEqual(entry.find(ns + "link").attrib["href"], expected)
            self.assertEqual(
                entry.findtext(ns + "summary"), rss.findtext("description")
            )
        self.assertEqual(len(set(ids)), 4)

    def test_untrusted_or_inconsistent_input(self):
        for root in [
            "http://site.test/stage/",
            "https://x@foo.test/stage/",
            "https://store.example/a?b/",
            "https://store.example/../",
            "https://store.example/test/#",
        ]:
            with self.assertRaises(Invalid):
                files(self.data | {"root": root})
        for sku in ["<script>", None, 5, " a", "a/b"]:
            with self.assertRaises(Invalid):
                files(self.data | {"sku": sku})
        for update in (
            {"at": "2026-02-29T10:00:00Z"},
            {"price": True},
            {"before_coupon": 0},
            {"minimum": -1},
            {"fee": 1.5},
            {"test_total": 90000},
            {"address": "private"},
            {"price": 10000},
            {"at": "2026-01-01T00:00:00Z"},
        ):
            data = copy.deepcopy(self.data)
            data["checks"][1].update(update)
            with self.assertRaises(Invalid):
                files(data)
        with self.assertRaises(Invalid):
            files(self.take(2), self.data)
        with self.assertRaises(Invalid):
            files(self.data, self.take(1) | {"sku": "OTHER"})
        changes = copy.deepcopy(self.take(1))
        changes["checks"][0]["fee"] += 1
        with self.assertRaises(Invalid):
            files(self.data, changes)
        for count in (0, 501):
            with self.assertRaises(Invalid):
                files(self.data | {"checks": [self.data["checks"][0]] * count})

    def test_repeat_protection_and_omissions(self):
        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "merchants.zip"
            src = Path(tmp) / "items.json"
            args = [sys.executable, "-B", "-m", "tools.update_pack", src, out]
            src.write_text('{"root":1,"root":2}')
            self.assertNotEqual(
                subprocess.run(args, check=False, capture_output=True).returncode, 0
            )
            self.assertFalse(out.exists())
            src.write_bytes(SAMPLE.read_bytes())
            subprocess.run(args, check=True, capture_output=True)
            self.assertEqual(out.read_bytes(), package(self.data))
            src.write_text(json.dumps(self.take(2)))
            self.assertNotEqual(
                subprocess.run(args, check=False, capture_output=True).returncode, 0
            )
            self.assertEqual(out.read_bytes(), package(self.data))

    def test_real_reader_reload(self):
        results = json.loads(REPORT.read_bytes())
        plans = {
            "connected": (
                [1, 2, 3, 4, 5, 5, 4, 5],
                [[1], [2], [], [3], [4], [], [], []],
            ),
            "new": ([5, 5], [[1, 2, 3, 4], []]),
            "gap": ([1, 5, 5], [[1], [2, 3, 4], []]),
        }
        self.assertEqual(set(results), set(plans))
        for name, (sizes, seen) in plans.items():
            self.assertEqual(set(results[name]), {"auto", "rss", "atom"})
            for mode, records in results[name].items():
                for i, (row, n, new) in enumerate(
                    zip(records, sizes, seen, strict=True)
                ):
                    self.assertEqual(row["n"], n)
                    self.assertEqual(
                        row["zip"], hashlib.sha256(package(self.take(n))).hexdigest()
                    )
                    self.assertEqual(row["links"], [f"events/{v}.html" for v in new])
                    paths = [r[0] for r in row["requests"]]
                    expected = ["/a/"] if mode == "auto" and i == 0 else []
                    self.assertEqual(
                        paths,
                        expected + ["/a/atom.xml" if mode == "atom" else "/a/rss.xml"],
                    )
                    self.assertTrue(all(r[1] == 200 for r in row["requests"]))
