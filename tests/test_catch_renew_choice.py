import io
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from itertools import product
from pathlib import Path

from optional import catch_renew_choice as lab
from optional import catch_renew_choice_kit as kit
from tools.offerwatch_renew_choice import simulate


class ChoiceLab(unittest.TestCase):
    def test_goal_swap(self):
        save, back = (lab.compute()[g] for g in lab.GOALS)
        for row in [save, back]:
            self.assertEqual(row["matched"], {"correct": 24})
            self.assertEqual(row["held"], 8)
            self.assertEqual(row["swapped"]["correct"], 16)
            self.assertEqual(row["swapped"]["missed"], 2)
            self.assertEqual(row["swapped"]["unrequested"], 2)
        self.assertEqual([save["swapped"]["late"], back["swapped"]["late"]], [4, 2])
        self.assertEqual([save["swapped"]["early"], back["swapped"]["early"]], [2, 4])

    def test_kit(self):
        with (
            tempfile.TemporaryDirectory() as d,
            zipfile.ZipFile(io.BytesIO(kit.bundle())) as z,
        ):
            self.assertEqual(z.namelist(), sorted([*kit.engine(), "실습.html"]))
            z.extractall(d)
            out = subprocess.check_output(
                [sys.executable, "-I", "-B", "-S", "demo.py"], cwd=d
            )
            self.assertIn("6건 일치", out.decode())
            self.assertEqual(sorted(p.name for p in Path(d).iterdir()), z.namelist())

    def test_state_machines_agree(self):
        cases = []
        expected = []

        def point(i, price):
            return {
                "shop": "demo",
                "zone": "04524",
                "at": i + 1,
                "items": [{"sku": "A", "price": price or 99, "available": bool(price)}],
            }

        for a, other, goal, min_diff in product(
            [99, 100, 101], product([0, 98, 100, 101], repeat=4), lab.GOALS, [1, 2]
        ):
            rows = [point(i, p) for i, p in enumerate([a, *other])]
            pref = {"cap": 100, "goal": goal, "sku": "A", "minimum": min_diff}
            cases.append([rows, pref])
            expected.append(simulate(rows, pref))
        js = r"""
        const fs=require("node:fs");
        const code=fs.readFileSync(process.argv[1],"utf8").match(/<script id="model">([\s\S]*?)<\/script>/)[1]
        const run=require("node:vm").runInNewContext(code+"\n;simulate")
        process.stdout.write(JSON.stringify(JSON.parse(fs.readFileSync(0)).map(([r,p])=>run(r,p).selected)))
        """
        out = subprocess.check_output(
            ["node", "-e", js, lab.ROOT / kit.PAGE], input=json.dumps(cases).encode()
        )
        self.assertEqual(json.loads(out), expected)
        self.assertEqual(len(cases), 3072)
