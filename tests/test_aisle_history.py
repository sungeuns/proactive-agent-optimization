"""Independent fixtures for SKU grouping and framed daily files."""

import json
import shutil
import subprocess
import unittest
from pathlib import Path

from optional import aisle_history as a


class AisleHistory(unittest.TestCase):
    def test_numeric_original_and_prefix(self):
        self.assertEqual(a.fnv("0001"), 0xB4EDD142)
        self.assertEqual(a.fnv("1"), 0x340CA71C)
        self.assertEqual(
            [a.bucket(a.fnv("123456"), k) for k in a.WIDTHS], [0, 9, 38, 153]
        )
        with self.assertRaises(ValueError):
            a.fnv("１")

    def test_exact_and_bulk_json_model(self):
        def size(obj):
            return len(json.dumps(obj, separators=(",", ":")).encode())

        ids = ["001", "1234", "120416"]
        values = [2, 123456, 0]
        total = sum(a.single(i, v) for i, v in zip(ids, values, strict=True))
        self.assertEqual(
            total - 4, size(ids) + size(list(zip(ids, values, strict=True)))
        )
        for i, p in zip(ids, values, strict=True):
            self.assertEqual(
                a.single(i, p) + a.delta(p),
                size([i]) + size([[i, f"{p // 100}.{p % 100:02}"]]),
            )

    def test_sharing_and_first_qualified(self):
        names = {1: "1", 2: "2", 3: "0001"}
        catalog = {
            1: [100, 100, None, 95] + [80] * 24,
            2: [100, 100, 95, 89] + [98] * 24,
            3: [100] * 28,
        }
        agents = {7: [(1, 1), (2, 1)], 9: [(1, 1)]}
        row = a.compute(catalog, names, agents, {})["modes"]["daily"]
        self.assertEqual(row["hits"]["first"], 3)
        self.assertEqual(row["hist"], [(1, 3), (2, 1)])
        one, sixteen, _, _, _ = row["days"][0]["feeds"]
        self.assertEqual(one["reads"], 2)
        self.assertEqual(one["received"], 4)
        self.assertEqual(sixteen["reads"], 2)
        self.assertEqual(sixteen["shared"], 1)
        self.assertEqual(row["days"][0]["exact"]["unknown"], 2)
        self.assertEqual(row["days"][2]["users"], 0)

    @unittest.skipUnless(shutil.which("node"), "Node product cross-check")
    def test_actual_group_numbers_and_padded_lengths(self):
        names = {i: str(i).zfill(7) for i in range(675)}
        rows = {
            i: [(i * 89 + t) % 25000 + 1 if (t + i) % 7 else None for t in range(28)]
            for i in names
        }
        order = {
            i: tuple(a.bucket(a.fnv(name), k) for k in a.WIDTHS)
            for i, name in names.items()
        }
        book = a.publication(rows, names, order)
        cases = []
        expected = []
        for t in (2, 9, 27):
            prices = [
                [names[i], f"{v[t] // 100}.{v[t] % 100:02}"]
                for i, v in rows.items()
                if v[t]
            ]
            for j, k in enumerate(a.WIDTHS):
                cases.append([t + 1, k, prices])
                expected.append(
                    [
                        a.fixed_width(t + 1, k, book[t][j]) * k,
                        [order[i][j] for i, v in rows.items() if v[t]],
                    ]
                )
        script = """
const app = require("./tools/aisle.js")
const cases = JSON.parse(require("fs").readFileSync(0, "utf8"))
const scope={store:"market",country:"US",currency:"USD",edition:"one"}
console.log(JSON.stringify(cases.map(([step,parts,prices])=>{
 const body=app.create({scope,step,parts,prices,observedAt:step*86400,validUntil:(step+1)*86400,approved:true})
 return [body.length, prices.map(([id])=>app.group(id,parts))]
})))
"""
        actual = subprocess.run(
            ["node", "-e", script],
            cwd=Path(__file__).resolve().parents[1],
            text=True,
            input=json.dumps(cases),
            capture_output=True,
            check=True,
            timeout=12,
        )
        self.assertEqual(expected, json.loads(actual.stdout))

    def test_aggregate_and_stress(self):
        raw = a.OUT.read_bytes()
        payload = json.loads(raw)["inputs"]
        result = a.report(payload)
        self.assertEqual(a.canonical(result), raw)
        for sample in result["samples"].values():
            for row in sample.values():
                all_methods = row["methods"]
                for k in a.WIDTHS:
                    method = all_methods[str(k)]
                    self.assertEqual(method["head"], row["lists"]["count"])
                    self.assertGreaterEqual(method["fixedBody"], method["decimal"])
                    self.assertLessEqual(
                        method["fixedOrigin"], method["fixedPublished"]
                    )
                    self.assertLessEqual(method["get"], method["reads"])
        payload["sha256"] = "0" * 64
        with self.assertRaises(ValueError):
            a.unpack(payload)
