"""The private page and distributor must agree byte for byte on the public feed."""

import itertools
import json
import random
import re
import subprocess
import unittest
from pathlib import Path

from tools import offerwatch_renew_dropboard as b

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "docs/renew-dropboard.ko.html"
DATE = b.day("2026-12-31")


def table(path):
    return (
        b.HEADER
        + "\n2026-12-31,Lab,X,1\n"
        + "".join(
            f"{b.iso(DATE - i)},Lab,A,{v}\n" for i, v in enumerate(reversed(path)) if v
        )
    ).encode()


JS = """
const vm=require("node:vm"), fs=require("node:fs");
const source=fs.readFileSync(process.argv[1],"utf8").match(/<script id="model">([\\s\\S]*?)<\\/script>/)[1];
const env={window:{}};
vm.runInNewContext(source,env);
const api=env.window.dropBoard;
const raw=JSON.parse(fs.readFileSync(0,"utf8"));
console.log(JSON.stringify(raw.map(text=>{
  try {const doc=api.parse(text); return [api.render(doc),api.windows(doc)];}
  catch {return false;}
})));
"""


class BoardParity(unittest.TestCase):
    def test_independent_paths(self):
        operations = 0
        for path in itertools.product([0, 1, 2, 3, 4, 5], repeat=5):
            shop, days = b.parse(table(path))
            notes = list(b.proof(shop, days, DATE))
            for cap in range(1, 6):
                expected = None
                for i in range(1, len(path)):
                    if path[i - 1] > cap >= path[i] > 0:
                        expected = DATE + i - 4
                    if path[i] == 0 or path[i] > cap:
                        expected = None
                found = [
                    b.day(r["entry"])
                    for r in notes
                    if r["floor"] <= cap < r["previous"]
                ]
                self.assertEqual(
                    found,
                    [expected] if expected and expected >= DATE - 2 else [],
                    (path, cap),
                )
                operations += 1
        self.assertEqual(operations, 38880)

    def test_same_seller_and_page(self):
        sample = re.search(
            '<textarea id="csv"[^>]*>([^<]+)</textarea>', PAGE.read_text()
        )[1].encode()
        rows = [sample, sample.replace(b"\n", b"\r\n"), sample[:-1]]
        rows += [table(p) for p in itertools.product([0, 1, 2, 3, 4], repeat=4)]
        randomizer = random.Random(34525)
        for _ in range(60):
            items = [
                f"{b.iso(DATE - i)},Z,{k},{randomizer.randint(1, 10**9)}"
                for k in (
                    "a",
                    "Aa",
                    "A",
                    "B-2",
                    "a_a",
                    "constructor",
                    "A_",
                    "a0",
                    "toString",
                )
                for i in range(4)
                if randomizer.random() < 0.85
            ]
            randomizer.shuffle(items)
            rows.append(("\n".join([b.HEADER, *items]) + "\n").encode())
        for cell in [
            "2000-02-29,Lab,A,1",
            "2025-02-29,Lab,A,1",
            "2026-12-14,_a,B,4",
            "2000-10-31,Lab,A,01",
            "2000-10-31,Lab,A,0",
            "2000-10-31,Lab,a,1000000001",
            "2000-10-31,Lab,A,9\r",
            "2000-10-31,Lab,,10",
            "2000-10-31,Lab,A,9\n2000-10-31,Lab,A,9",
        ]:
            rows.append((b.HEADER + "\n" + cell).encode())
        rows.extend(
            [
                b"",
                sample + b"\n",
                sample.replace(b"Lab", b"X", 1),
                b"\xef\xbb\xbf" + sample,
            ]
        )
        results = json.loads(
            subprocess.check_output(
                ["node", "-e", JS, str(PAGE)],
                input=b.encode([r.decode() for r in rows]),
                timeout=20,
            )
        )
        for r, answer in zip(rows, results, strict=True):
            try:
                shop, days = b.parse(r)
            except ValueError:
                self.assertIs(answer, False, r[:128])
                continue
            docs = b.public(shop, days, max(days))
            self.assertEqual(
                answer,
                [docs[k].decode() for k in ["drops.jsonl", "windows.jsonl"]],
                r[:128],
            )
