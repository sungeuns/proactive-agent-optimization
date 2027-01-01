"""Compare browser and Python decisions, repair questions and normalized CSV."""

import json
import random
import subprocess
import unittest
from pathlib import Path

from tools import offerwatch_renew_tracegap as gaps

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "docs/renew-tracegap.ko.html"
EXAMPLE = ROOT / "examples/renew-tracegap/example.csv"
SCRIPT = r"""
const fs = require("node:fs");
const vm = require("node:vm");
const html = fs.readFileSync(process.argv[1], "utf8");
const model = html.match(/<script id="model">([\s\S]*?)<\/script>/)[1];
const {parse, run, csv, example} = vm.runInNewContext(
    model + "\n;({parse, run, csv, example})"
);
const results = JSON.parse(fs.readFileSync(0, "utf8")).map(([text, cap]) => {
    const rows = parse(text);
    return [csv(rows), run(rows, cap)];
});
process.stdout.write(JSON.stringify([csv(example()), results]));
"""


def journal(rng, size, trial):
    n = 64 if trial == 0 and size <= 32 else rng.randint(1, 8)
    labels = ["s", "0-first", "AB.1_c", "Z" * 64] + [f"P-{i}" for i in range(4, n)]
    cap = rng.choice([1, 100000, 999999999, rng.randint(2, 999999998)])
    rows = []
    for sku in labels[:n]:
        for revision in range(1, size + 1):
            price = rng.choice(
                [
                    max(1, cap - 1),
                    cap,
                    min(999999999, cap + 1),
                    rng.randint(1, 999999999),
                ]
            )
            stock = 1
            if revision > 1:
                if rng.random() < 0.33:
                    price = ""
                stock = rng.choice([0, 1, 1, 1, ""])
            rows.append(f"{sku},r{revision},{price},{stock}")
    rng.shuffle(rows)
    newline = rng.choice(["\n", "\r\n", "\r"])
    raw = newline.join([gaps.HEADER, *rows])
    return rng.choice(["", "\ufeff"]) + raw + rng.choice(["", newline]), cap


class TraceGapParity(unittest.TestCase):
    def test_cross_language(self):
        rng = random.Random(313)
        cases = [
            journal(rng, size, trial)
            for size in (2, 3, 4, 5, 8, 16, 32, 64)
            for trial in range(64)
        ]
        sample, results = json.loads(
            subprocess.check_output(
                ["node", "-e", SCRIPT, PAGE],
                input=json.dumps(cases).encode(),
                timeout=16,
            )
        )
        self.assertEqual(sample.encode(), EXAMPLE.read_bytes())
        self.assertEqual(len(results), 512)
        for i, ((text, cap), (csv, decisions)) in enumerate(
            zip(cases, results, strict=True)
        ):
            with self.subTest(case=i, cap=cap):
                groups = gaps.parse(text.encode())
                self.assertEqual(gaps.render(groups), csv.encode())
                self.assertEqual(gaps.audit(groups, cap), decisions)
