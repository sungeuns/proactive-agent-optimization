"""Compare checkout decisions in the offline page and Python on the same CSV."""

import csv
import io
import json
import subprocess
import unittest
from pathlib import Path
from random import Random

from optional import catch_renew_charge_cases as plan
from tools import offerwatch_renew_charge as charge

PAGE = Path(__file__).resolve().parents[1] / "docs" / "renew-charge.ko.html"
REPLAY = r"""
const fs = require("node:fs");
const vm = require("node:vm");
const assert = require("node:assert/strict");
const html = fs.readFileSync(process.argv[1], "utf8");
const model = html.match(/<script id="model">([\s\S]*?)<\/script>/)[1];
const {parse, run, methods} = vm.runInNewContext(model + "\n;({parse, run, methods})");
const files = JSON.parse(fs.readFileSync(0, "utf8"));
const results = files.map(raw => {
    const rows = parse(raw), result = {};
    for (const method of methods) {
        const {eligible, steps, ...summary} = run(rows, method);
        if ("eligible" in result) assert.equal(eligible, result.eligible);
        result.eligible = eligible;
        result[method] = summary;
    }
    return result;
});
process.stdout.write(JSON.stringify(results));
"""


def scene_rows(scene):
    # Replay only what a saved watch and a checkout record would expose.
    # The intermediate page revision is unavailable to these four methods.
    loose, old, _, actual, discounted_b = plan.ALL[scene]
    ends = plan.stage(scene, False)["ends"]
    for sku in plan.TARGETS:
        f = sku == "OW-F"
        yield (
            sku,
            101000 if f and loose else 100000,
            100000,
            1000,
            96000 if sku == "OW-B" and not discounted_b else 95000,
            4000,
            old if f else 0,
            actual if f else 0,
            int(not (scene == "held" and sku == "OW-C")),
            ends[sku],
        )


def varied_rows(rng):
    codes = ["1-A", "Z.2", "a_b", "m" * 64]
    rng.shuffle(codes)
    for sku in codes:
        base = rng.choice((1, 99000, 999998998, rng.randint(10, 10**7)))
        shipping = rng.randrange(base)
        # Place either threshold within one won of a fee boundary.
        room = rng.choice((-1, 0, 1, 499, 500, 501, 1000))
        cap_room, saving_room = rng.sample((room, 1000), 2)
        yield (
            sku,
            base + saving_room + 1,
            max(1, base + cap_room),
            1,
            base - shipping,
            shipping,
            rng.choice((0, 1, 500, 1000, 1001)),
            rng.choice((0, 1, 500, 1000, 1001)),
            int(rng.randrange(4) != 0),
            rng.choice((1, 2, 3, 4, 5, 6, 7, 86400)),
        )


def encode(rows, i=0):
    buf = io.StringIO(newline="")
    writer = csv.writer(
        buf,
        quoting=csv.QUOTE_ALL if i % 2 else csv.QUOTE_MINIMAL,
        lineterminator=("\n", "\r\n", "\r")[i % 3],
    )
    writer.writerow(charge.HEADER.split(","))
    writer.writerows(rows)
    return ("\ufeff" if i % 5 == 1 else "") + buf.getvalue()


class ChargeParity(unittest.TestCase):
    def test_saved_watches(self):
        rng = Random(309)
        files = {name: encode(scene_rows(name)) for name in plan.ALL}
        self.assertEqual(len(files), 14)
        self.assertEqual(files["over1"], charge.EXAMPLE)
        files.update((i, encode(varied_rows(rng), i)) for i in range(1000))
        output = subprocess.run(
            ["node", "-e", REPLAY, str(PAGE)],
            input=json.dumps(list(files.values())).encode(),
            stdout=subprocess.PIPE,
            check=True,
            timeout=30,
        )
        results = json.loads(output.stdout)
        for (name, raw), got in zip(files.items(), results, strict=True):
            with self.subTest(case=name):
                self.assertEqual(got, charge.audit(raw.encode()))
