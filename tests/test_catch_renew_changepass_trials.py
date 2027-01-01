import io
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from optional import catch_renew_changepass as study
from optional import catch_renew_changepass_kit as kit
from optional import catch_renew_changepass_select as origin


class Evidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.summary = study.compute()

    def test_rebuilt(self):
        self.assertEqual(self.summary, json.loads(study.OUT.read_bytes()))
        self.assertEqual(self.summary["reference"]["cart"]["cartCalls"], 256)
        self.assertEqual(self.summary["reference"]["full"]["requests"], 4)
        self.assertEqual(self.summary["reference"]["history"]["requests"], 36)
        for count in self.summary["refresh"].values():
            self.assertEqual(count["requests"], 24)

    def test_equal_work(self):
        reference = self.summary["reference"]
        for mode, http, wire, queries, php in [
            ("cart", 256, 157888, 19962, 11047770),
            ("full", 4, 5698, 1196, 249455),
        ]:
            row = reference[mode]
            self.assertEqual(row["items"], 256)
            self.assertEqual(
                (row["requests"], row["wireBytes"], row["queries"], row["phpUs"]),
                (http, wire, queries, php),
            )
        cart_ns = full_ns = 0
        for installation in study.PINS:
            for bench in study.load(installation)["bench"].values():
                batch = bench["full"]
                bulk = batch["end"] - batch["start"]
                separate = sum(q["end"] - q["start"] for q in bench["carts"])
                self.assertEqual(len(bench["carts"]), 64)
                self.assertTrue(31.6 < separate / bulk < 35.2)
                cart_ns += separate
                full_ns += bulk
        self.assertEqual((cart_ns, full_ns), (13565692716, 414414096))

    def test_display(self):
        for name, timely, bad in [
            ("old", 152, 40),
            ("cart", 38, 0),
            ("full", 152, 0),
            ("board", 152, 8),
            ("bits", 134, 8),
            ("patch", 152, 8),
        ]:
            row = self.summary["methods"][name]
            self.assertEqual(
                (row["displayOpportunities"], row["timely"], row["badDisplay"]),
                (152, timely, bad),
            )
            self.assertEqual((row["targets"], row["eligible"]), (1536, 1496))
        for fmt in ["html", "json"]:
            full = self.summary["formats"][fmt]["full"]
            self.assertEqual(
                [full[k] for k in ("timely", "wrong", "caught")], [76, 0, 748]
            )

    def test_counterexamples(self):
        for scene, rows in self.summary["scenes"].items():
            for method in ("bits", "patch", "board"):
                self.assertEqual(rows[method]["wrong"], 8 if scene == "blind" else 0)
                self.assertEqual(
                    rows[method]["fallbacks"],
                    4 * int(scene == "lag" or (scene == "gap" and method != "board")),
                )
        self.assertLess(
            self.summary["methods"]["full"]["wireBytes"],
            self.summary["methods"]["patch"]["wireBytes"],
        )
        self.assertEqual(self.summary["scenes"]["all"]["bits"]["missed"], 213)

    def test_altered_frame(self):
        shop = study.load("first")
        shop["trials"][0]["trials"][0]["frames"][0][0][0] = 0
        with self.assertRaisesRegex(ValueError, "frame time"):
            study.audit(shop, False)

    def test_fabricated_charge(self):
        shop = study.load("first")
        shop["trials"][0]["middle"]["result"]["rows"]["OW-A"][2] = True
        with self.assertRaisesRegex(ValueError, "intermediate quote"):
            study.audit(shop, False)

    def test_early_approval(self):
        shop = study.load("first")
        t = shop["trials"][0]["trials"][2]
        t["answers"]["OW-A"][0] = t["start"]
        with self.assertRaisesRegex(ValueError, "decision"):
            study.audit(shop, False)

    def test_selector(self):
        report = origin.compute()
        for name, body, wire, n in [
            ("single", 10044, 27678, 0),
            ("choose", 8628, 26262, 12),
        ]:
            row = report["methods"][name]
            self.assertEqual(
                (row["bodyBytes"], row["wireBytes"], row["patch"]), (body, wire, n)
            )
            self.assertEqual(
                (row["requests"], row["items"], row["eligible"], row["queries"]),
                (36, 2304, 2244, 10806),
            )
        for scene, rows in report["scenes"].items():
            self.assertEqual(
                rows["choose"]["patch"], 6 if scene in ("quiet", "few") else 0
            )

    def test_altered_choice(self):
        shop = origin.load()
        shop["records"][0]["trials"][0][1]["result"]["signal"]["bits"] = "1" * 16
        with self.assertRaisesRegex(ValueError, "choice"):
            origin.audit(shop)

    def test_altered_size(self):
        shop = origin.load()
        shop["records"][0]["trials"][0][0]["trace"][0][5] -= 1
        with self.assertRaisesRegex(ValueError, "gzip"):
            origin.audit(shop)

    def test_spare_entry(self):
        shop = origin.load()
        shop["metrics"].append(shop["metrics"][0])
        with self.assertRaisesRegex(ValueError, "unattributed"):
            origin.audit(shop)

    def test_demo(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            zipfile.ZipFile(io.BytesIO(kit.bundle())) as z,
        ):
            self.assertIsNone(z.testzip())
            self.assertEqual(set(z.namelist()), set(kit.engine()) | {"실습.html"})
            z.extractall(folder)
            before = set(Path(folder).iterdir())

            def run(name, raw=None):
                return subprocess.check_output(
                    [sys.executable, "-B", "-I", "-S", name],
                    input=raw,
                    cwd=folder,
                    timeout=8,
                ).decode()

            demo = run("demo.py")
            for label in [
                "OW-C 구매 불가",
                "OW-B 99,000원",
                "OW-D 100,000원",
                "알림 0건",
            ]:
                self.assertIn(label, demo)
            self.assertEqual(demo.count("전부 재확인 4 개"), 2)
            self.assertEqual(json.loads(run("change.py", b"{}")), study.cp.HOLD)
            self.assertEqual(before, set(Path(folder).iterdir()))
