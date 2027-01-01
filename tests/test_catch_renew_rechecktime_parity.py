"""Cross-check exact, rounded and deadline-sensitive review times in both runtimes."""

import json
import random
import subprocess
import unittest
from pathlib import Path

from tools import offerwatch_renew_rechecktime as clock

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "docs/renew-rechecktime.ko.html"
EXAMPLE = ROOT / "examples/renew-rechecktime/example.csv"
AT = 1800000000000
SCRIPT = r"""
const fs = require("node:fs"), vm = require("node:vm");
const html = fs.readFileSync(process.argv[1],"utf8");
const model = html.match(/<script id="model">([\s\S]*?)<\/script>/)[1];
const {parse,csv,example,evaluate} = vm.runInNewContext(
    model + "\n;({parse,csv,example,evaluate})"
);
const cases = JSON.parse(fs.readFileSync(0,"utf8"));
const results = cases.map(([raw, queries]) => {
    const rows = parse(raw);
    return [csv(rows), queries.map(args=>evaluate(rows,...args))];
});
process.stdout.write(JSON.stringify([csv(example()),results]));
"""


def generate(rng, size, trial):
    # Include simultaneous expirations and a party larger than the entire stock.
    shared = rng.randint(1, 25000)
    rows = [
        (
            rng.choice([1, shared, shared, rng.randint(1, 25000), clock.DAY]),
            rng.randint(1, 50),
        )
        for _ in range(size)
    ]
    rng.shuffle(rows)
    free = rng.randint(0, 10)
    stock = sum(q for _, q in rows) + free
    want = rng.choice([1, stock, stock + 1, free + 1, rng.randint(1, stock)])
    step = rng.choice([1, 1000, 60000, rng.randint(1, 60000)])
    cost = rng.choice([0, 1, 60000, rng.randint(1, 60000)])
    # Compare immediately before, at and immediately after one completion time.
    finish = clock.evaluate(rows, stock, want, step, clock.DAY, cost)["finish"]
    boundary = finish if finish is not None else rng.randint(1, clock.DAY)
    queries = [
        [stock, want, step, min(clock.DAY, max(1, boundary + d)), cost]
        for d in (-1, 0, 1)
    ]
    newline = ("\r\n", "\n", "\r")[trial % 3]
    text = newline.join([clock.HEADER, *(f"{t},{q}" for t, q in rows)])
    return rng.choice(["", "\ufeff"]) + text + rng.choice(["", newline]), queries


class RecheckTimeParity(unittest.TestCase):
    def test_cross_language(self):
        rng = random.Random(315)
        cases = [
            generate(rng, size, trial)
            for size in (1, 2, 3, 4, 8, 16, 64, 128)
            for trial in range(128)
        ]
        sample, results = json.loads(
            subprocess.check_output(
                ["node", "-e", SCRIPT, PAGE],
                input=json.dumps(cases).encode(),
                timeout=16,
            )
        )
        self.assertEqual(sample.encode(), EXAMPLE.read_bytes())
        self.assertEqual(len(results), 1024)
        for index, ((raw, queries), (text, answers)) in enumerate(
            zip(cases, results, strict=True)
        ):
            with self.subTest(index=index):
                rows = clock.parse(raw.encode())
                self.assertEqual(rows, clock.parse(text.encode()))
                for args, answer in zip(queries, answers, strict=True):
                    self.assertEqual(answer, clock.evaluate(rows, *args))
                    due = AT + answer["review"] if answer["timely"] else None
                    self.assertEqual(clock.hint(rows, *args, at=AT), {"reviewAt": due})
