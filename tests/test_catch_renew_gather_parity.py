"""Exercise the browser and Python model against identical staggered requests."""

import csv
import io
import json
import subprocess
import unittest
from pathlib import Path
from random import Random

from tools import offerwatch_renew_gather as lab

PAGE = Path(__file__).resolve().parents[1] / "docs" / "renew-gather.ko.html"
RUN = r"""
const fs = require("node:fs");
const vm = require("node:vm");
const html = fs.readFileSync(process.argv[1], "utf8");
const model = html.match(/<script id="model">([\s\S]*?)<\/script>/)[1];
const {parse, run, example, csv} = vm.runInNewContext(
    model + "\n;({parse, run, example, csv})"
);
const samples = ["default","clustered","sparse","changed"].map(name=>[csv(example(name)),60]);
const files = JSON.parse(fs.readFileSync(0,"utf8"));
const results = samples.concat(files).map(([raw,delay])=>{
  const rows=parse(raw);
  return Object.fromEntries(["one","drain","wait","board"].map(k=>{
    const {steps,...summary}=run(rows,k,delay);
    return [k,summary];
  }));
});
process.stdout.write(JSON.stringify({samples,results}));
"""


def varied(rng, n):
    codes = ["Z", "1-A", "A.b_2", "m" * 64] + [f"P-{i}" for i in range(4, n)]
    rng.shuffle(codes)
    for sku in codes:
        arrive = rng.choice(
            (0, 1, 25, 30, 30, 490, 500, 1000, 59999, rng.randint(0, 999))
        )
        length = rng.choice((1, 26, 27, 28, 45, 60, 87, 500, rng.randint(1, 3000)))
        deadline = min(60000, arrive + length)
        changed = (
            rng.choice((None, None, 1, arrive, rng.randint(1, arrive)))
            if arrive
            else None
        )
        yield sku, arrive, deadline, changed


def encode(rng, i):
    buf = io.StringIO(newline="")
    writer = csv.writer(
        buf,
        quoting=csv.QUOTE_ALL if i % 2 else csv.QUOTE_MINIMAL,
        lineterminator=("\n", "\r\n", "\r")[i % 3],
    )
    writer.writerow(lab.HEADER.split(","))
    n = 64 if i % 50 == 0 else rng.randint(4, 24)
    writer.writerows(varied(rng, n))
    data = buf.getvalue()
    if i % 7 == 2:
        data = data.rstrip("\r\n")
    delay = rng.choice((0, 1, 25, 60, 500, rng.randint(0, 500)))
    return ("\ufeff" if i % 5 == 1 else "") + data, delay


class GatherParity(unittest.TestCase):
    def test_staggered(self):
        rng = Random(311)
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
        self.assertEqual(samples[0][0], lab.EXAMPLE)
        for i, ((raw, delay), got) in enumerate(
            zip(samples + files, data["results"], strict=True)
        ):
            with self.subTest(case=i, wait=delay):
                rows = lab.parse(raw.encode())
                self.assertEqual(got, {m: lab.run(rows, m, delay) for m in lab.METHODS})
