"""Unit-level price checks and end-to-end evidence for distinct SKU revalidation."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from optional import catch_renew_wave as study
from optional import catch_renew_wave_adapter as adapter
from optional import catch_renew_wave_scale as scale
from tools import offerwatch_renew_wave as tool
from tools import offerwatch_renew_wave_woo as woo


def pair():
    head = "shop,zone,revision,sku,unit,shipping,fee,stock,held\n"
    public = head + "".join(f"demo,04524,r1,OW-{k},96000,4000,0,1,0\n" for k in "DCBA")
    return public.encode(), woo.convert("demo", "04524", "r1", woo.examples().values())


class InputTest(unittest.TestCase):
    def test_mixed(self):
        self.assertEqual(
            tool.audit(tool.EXAMPLE.encode()),
            {
                "count": 4,
                "stockErrors": 1,
                "priceErrors": 1,
                "match": 2,
                "blocked": True,
                "examples": ["OW-B", "OW-C"],
            },
        )

    def test_keys(self):
        p, c = pair()
        self.assertFalse(tool.audit(tool.combine(p, c))["blocked"])
        for a, b in (
            (b"demo", b"DEMO"),
            (b"OW-A", b"OW-B"),
            (b"OW-C", b"ow-c"),
            (b"r1", b"r2"),
            (b"04524", b"63122"),
            (b"1,100000", b"0,100000"),
        ):
            with self.assertRaises(ValueError):
                tool.combine(p, c.replace(a, b, 1))
        with self.assertRaises(ValueError):
            tool.combine(p, c + c.splitlines(True)[1])

    def test_input_boundaries(self):
        for a, b in (
            ("95000", "3e5"),
            ("4000", "04000"),
            ("95000", "999999999"),
            ("2,0,1", "2,3,1"),
            ("OW-A", "=SUM"),
            ("OW-A", "ow-b"),
            ("99000", ""),
            ("OW-C", "C\nX"),
        ):
            with self.assertRaises(ValueError):
                tool.audit(tool.EXAMPLE.replace(a, b, 1).encode())
        for raw in (b"\xff", b"a" * 65537, tool.EXAMPLE.encode() + b"\n"):
            with self.assertRaises(ValueError):
                tool.audit(raw)

    def test_gate(self):
        p, c = pair()
        with tempfile.TemporaryDirectory() as folder:
            f = Path(folder) / "x.csv"
            for raw, exit_code in (
                (tool.combine(p, c), 0),
                (tool.EXAMPLE.encode(), 3),
                (b"x", 2),
            ):
                f.write_bytes(raw)
                r = subprocess.run(
                    [sys.executable, "-I", "-B", "-S", tool.__file__, f, "--gate"],
                    check=False,
                    capture_output=True,
                )
                self.assertEqual(r.returncode, exit_code)
                self.assertNotIn(b"OW-", r.stdout + r.stderr)
                if exit_code == 2:
                    self.assertFalse(r.stdout)
                else:
                    self.assertEqual(json.loads(r.stdout)["blocked"], exit_code == 3)


class Measured(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = study.compute()

    def test_report(self):
        self.assertEqual(json.loads(study.OUT.read_bytes()), self.doc)
        self.assertEqual(len(self.doc["outcomes"]), 20)
        for arm in ("all", "eight", "cart", "one"):
            rows = [r for k, r in self.doc["outcomes"].items() if k.endswith("-" + arm)]
            self.assertEqual(sum(r["targets"] for r in rows), 496)
            self.assertEqual(sum(r["faceTargets"] for r in rows), 48)
            self.assertTrue(
                all(not r.get("falseDisplay") and not r.get("wrong") for r in rows)
            )
            if arm in ("all", "eight"):
                self.assertTrue(
                    all(
                        r["confirmed"] == r["targets"]
                        and r["visible"] == r["faceTargets"]
                        for r in rows
                    )
                )

    def test_missed_exception(self):
        for fmt in ("html", "json"):
            a, b = (
                self.doc["outcomes"][f"risk-{fmt}-{m}"] for m in ("blind", "repair")
            )
            self.assertEqual((a["wrong"], a["falseDisplay"]), (4, 4))
            self.assertFalse(b.get("falseDisplay"))
            self.assertEqual((a["visible"], b["visible"]), (10, 10))

    def test_mutated_receipts(self):
        data = study.load("first")
        row = data["trials"][0]
        for obj, key, value in (
            (row["decisions"]["OW-A"], 2, False),
            (row["frames"][1][1], 1, "OW-A"),
            (row["calls"][0]["result"], "total", 100001),
            (data["bench"]["risk"]["costs"]["all"][0]["result"]["rows"]["OW-C"], 4, 0),
            (data["metrics"][0], 0, 1),
        ):
            old = obj[key]
            obj[key] = value
            with self.assertRaises(ValueError):
                study.audit(data, False)
            obj[key] = old

    def test_scale_and_wait(self):
        doc = scale.compute()
        self.assertEqual(doc, json.loads(scale.OUT.read_bytes()))
        winning = [
            n for n, r in doc["summary"].items() if r["all"]["one"]["bothTenfold"]
        ]
        self.assertEqual(winning, ["32", "64"])
        for rows in doc["runs"].values():
            self.assertLess(
                rows["1"]["one"]["elapsedNs"], rows["1"]["catalog"]["elapsedNs"]
            )

    def test_saved_guest_bodies(self):
        data = json.loads(
            (study.OUT.parent / "catch-renew-wave-adapter.json").read_bytes()
        )
        adapter.check(data)
        data["checks"][2]["report"]["blocked"] = False
        with self.assertRaises(ValueError):
            adapter.check(data)
