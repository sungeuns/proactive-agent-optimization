"""The device and the single-file browser must apply the same enrollment dates."""

import json
import random
import subprocess
import unittest

from optional import catch_renew_resume_kit as kit
from tools import offerwatch_renew_resume as feed

SCRIPT = r"""
const fs=require("node:fs");
const vm=require("node:vm");
const html=fs.readFileSync(process.argv[1],"utf8");
const model=html.match(/<script id="model">([\s\S]*?)<\/script>/)[1];
const {run,parse,csv,example}=vm.runInNewContext(model+"\n;({parse,run,csv,example})");
process.stdout.write(JSON.stringify([csv(example()),JSON.parse(fs.readFileSync(0,"utf8")).map(([text,j,c])=>run(parse(text),j,c))]));
"""


class Decision(unittest.TestCase):
    def test_cross_language(self):
        rng = random.Random(312)
        cases = []
        for size in (2, 4, 6, 8, 16, 32, 64):
            for _ in range(60):
                rows = [feed.u.HEADER]
                join = rng.randrange(1, size)
                for i in range(1, size + 1):
                    price = rng.randrange(95000, 97000)
                    fee = rng.choice([0, 0, 1, 1000])
                    held = 0 if i == join else int(rng.random() < 0.13)
                    rows.append(f"s,04524,r{i},OW-A,{price},4000,{fee},1,{held}")
                cases.append(
                    ["\n".join(rows) + "\n", join, rng.randrange(99500, 100500)]
                )
        sample, decisions = json.loads(
            subprocess.check_output(
                ["node", "-e", SCRIPT, kit.ROOT / kit.PAGE],
                input=json.dumps(cases).encode(),
                timeout=16,
            )
        )
        self.assertEqual(sample.encode(), kit.sample())
        for (raw, join, cap), actual in zip(cases, decisions, strict=True):
            self.assertEqual(feed.compare(raw.encode(), join, cap), actual)
