"""Cross-check minimal saved prices and witnesses against both Python implementations."""

import json
import random
import subprocess
import unittest
from pathlib import Path

from tools import offerwatch_renew_keepsake as store
from tools import offerwatch_renew_resume as feed

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "docs/renew-keepsake.ko.html"
EXAMPLE = ROOT / "examples/renew-keepsake/example.csv"
SCRIPT = r"""
const fs = require("node:fs");
const vm = require("node:vm");
const html = fs.readFileSync(process.argv[1], "utf8");
const model = html.match(/<script id="model">([\s\S]*?)<\/script>/)[1];
const {parse, run, csv, example} = vm.runInNewContext(
    model + "\n;({parse, run, csv, example})"
);
const cases = JSON.parse(fs.readFileSync(0, "utf8"));
const results = cases.map(([raw, requests])=>{
    const rows = parse(raw);
    return [csv(rows), requests.map(([join,cap])=>run(rows,join,cap))];
});
process.stdout.write(JSON.stringify([csv(example()), results]));
"""


def generate(rng, size, trial):
    sku = rng.choice(["OW-A", "0-demo", "w" * 64, "A.b_1"])
    lines = [feed.u.HEADER]
    valid = []
    for i in range(1, size + 1):
        unit = rng.choice([95000, 96000, 96000, 98000, rng.randint(1, 990000000)])
        shipping = rng.choice([0, 4000, 4000])
        fee = rng.choice([0, 0, 1, 500])
        stock = rng.choice([1, 4, 999999])
        held = stock if rng.random() < 0.2 else stock - 1
        if i == size - 1 and not valid:
            held = 0
        if stock > held and i < size:
            valid.append(i)
        if i == 1:
            first = unit + shipping + fee
        lines.append(f"demo,04524,r{i},{sku},{unit},{shipping},{fee},{stock},{held}")
    requests = [
        [valid[0], first],
        [rng.choice(valid), 100000],
        [valid[-1], unit + shipping + fee],
        [rng.choice(valid), rng.choice([1, 999999999, rng.randint(97000, 103000)])],
    ]
    newline = ("\r", "\n", "\r\n")[trial % 3]
    text = newline.join(lines) + rng.choice([newline, ""])
    return rng.choice(["", "\ufeff"]) + text, requests


class KeepsakeParity(unittest.TestCase):
    def test_cross_language(self):
        rng = random.Random(314)
        cases = [
            generate(rng, size, trial)
            for size in (2, 3, 4, 5, 8, 16, 32, 64)
            for trial in range(64)
        ]
        sample, outputs = json.loads(
            subprocess.check_output(
                ["node", "-e", SCRIPT, PAGE],
                input=json.dumps(cases).encode(),
                timeout=16,
            )
        )
        self.assertEqual(sample.encode(), EXAMPLE.read_bytes())
        for index, ((raw, requests), (text, answers)) in enumerate(
            zip(cases, outputs, strict=True)
        ):
            with self.subTest(index=index):
                timeline = feed.timeline(raw.encode())
                self.assertEqual(timeline, feed.timeline(text.encode()))
                packet = None
                state = {}
                for i, row in enumerate(timeline, 1):
                    items = feed.u.catalog(row)[3]
                    state = store.step(state, i, items)
                    packet = feed.publish(packet, row, i, i + 1)
                board = feed.decode(packet)
                (sku,) = state
                wall, points = state[sku]
                first = feed.total(feed.u.catalog(timeline[0])[3][sku])
                for (join, cap), answer in zip(requests, answers, strict=True):
                    expected = feed.witness(board, sku, join, cap, "continuous")
                    self.assertEqual(
                        answer,
                        {
                            "full": expected,
                            "saved": expected,
                            "fixed": expected is not None
                            if join == 1 and cap == first
                            else "unknown",
                            "wall": wall,
                            "points": [list(pair) for pair in points],
                            "bytes": len(store.pack(state)),
                        },
                    )
