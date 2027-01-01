"""Compare the seller's offline page and Python checker on the same CSV."""

import csv
import io
import json
import subprocess
import unittest
from pathlib import Path
from random import Random

from tools import offerwatch_renew_wave as wave

PAGE = Path(__file__).resolve().parents[1] / "docs" / "renew-wave.ko.html"
RUN = r"""
const fs = require("node:fs");
const vm = require("node:vm");
const html = fs.readFileSync(process.argv[1], "utf8");
const model = html.match(/<script id="model">([\s\S]*?)<\/script>/)[1];
const {parse, run, example, csv} = vm.runInNewContext(
    model + "\n;({parse, run, example, csv})"
);
const samples = ["default","clean","late","short"].map(name=>csv(example(name)));
const files = JSON.parse(fs.readFileSync(0, "utf8"));
const results = samples.concat(files).map(raw => run(parse(raw)));
process.stdout.write(JSON.stringify({samples, results}));
"""


def varied(rng, n):
    skus = ["Z", "1-A", "A.b_2", "m" * 64] + [f"P-{i}" for i in range(4, n)]
    rng.shuffle(skus)
    limit = 999999999
    for sku in skus:
        goal = rng.choice((1, 99000, 999999998, limit, rng.randint(1, limit)))
        unit = rng.randint(1, goal)
        fee = rng.randint(0, goal - unit)
        shipping = goal - unit - fee
        stock = rng.choice((0, 1, 999999, rng.randint(1, 999999)))
        held = rng.choice((0, stock, max(0, stock - 1), rng.randint(0, stock)))
        available = rng.choice((0, 1, int(stock > held)))
        total = min(limit, max(1, goal + rng.choice((-1, 0, 0, 1))))
        yield (
            sku,
            unit,
            shipping,
            fee,
            stock,
            held,
            available,
            total if available else None,
        )


def encode(rng, i):
    buf = io.StringIO(newline="")
    writer = csv.writer(
        buf,
        quoting=csv.QUOTE_ALL if i % 2 else csv.QUOTE_MINIMAL,
        lineterminator=("\n", "\r\n", "\r")[i % 3],
    )
    writer.writerow(wave.HEADER.split(","))
    n = 128 if i % 50 == 0 else rng.randint(4, 20)
    writer.writerows(varied(rng, n))
    data = buf.getvalue()
    if i % 7 == 2:
        data = data.rstrip("\r\n")
    return ("\ufeff" if i % 5 == 1 else "") + data


class WaveParity(unittest.TestCase):
    def test_public_predictions(self):
        rng = Random(310)
        files = [encode(rng, i) for i in range(1000)]
        proc = subprocess.run(
            ["node", "-e", RUN, str(PAGE)],
            input=json.dumps(files).encode(),
            stdout=subprocess.PIPE,
            check=True,
            timeout=30,
        )
        data = json.loads(proc.stdout)
        samples = data["samples"]
        self.assertEqual(len(samples), 4)
        self.assertEqual(samples[0], wave.EXAMPLE)
        for i, (raw, got) in enumerate(
            zip(samples + files, data["results"], strict=True)
        ):
            with self.subTest(case=i):
                self.assertEqual(got, wave.audit(raw.encode()))
