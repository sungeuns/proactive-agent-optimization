import copy
import io
import json
import subprocess
import unittest
import zipfile
from itertools import product

from optional import lantern_timing as lab
from tests.test_lantern_timing_reader import NOW, sample
from tools import lantern_timing_reader as reader
from tools.sale_times import Invalid


class Timing(unittest.TestCase):
    def test_parity(self):
        docs = []
        for wait, lead, early, limited, expiry, last, fmt in product(
            [0, 1, 60, 86400],
            [1, 2, 3600],
            (False, True),
            (False, True),
            [None, 0, 1, 62, 63, 86401, 90001],
            [None, False, True],
            ["html", "json"],
        ):
            doc = sample(
                fmt, expires=None if expiry is None else NOW + expiry, last=last
            )
            doc.update(at=NOW + wait, lead=lead, early=early, limited=limited)
            docs.append(json.dumps(doc))
        code = """
const {run}=require('./tools/lantern_timing.cjs');
const docs=JSON.parse(require('node:fs').readFileSync(0,'utf8'));
console.log(JSON.stringify(docs.map(run)));
"""
        node = json.loads(
            subprocess.check_output(
                ["node", "-e", code], input=json.dumps(docs), text=True, cwd=lab.ROOT
            )
        )
        self.assertEqual(len(node), 2016)
        self.assertEqual([reader.run(d.encode()) for d in docs], node)

    def test_zip(self):
        with zipfile.ZipFile(io.BytesIO(lab.plugin.package())) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(len(z.namelist()), 5)
            for name in z.namelist():
                self.assertTrue(name.startswith("offerwatch-lantern/"))
                self.assertNotIn("..", name)
            body = z.read("offerwatch-lantern/offerwatch-lantern.php")
            self.assertIn(b"Version: 0.2.0", body)
            self.assertIn(b"require_once __DIR__ . '/timing.php'", body)
            self.assertEqual(
                z.read("offerwatch-lantern/timing.php"),
                (lab.ROOT / "woocommerce/offerwatch-lantern/timing.php").read_bytes(),
            )

    def test_mutations(self):
        base = lab.load()
        for fields, bad in [
            (["orders"], 1),
            (["control", "held"], 8),
            (["control", "matched"], 1),
            (["trials", 0, "slots", 0, "display", "immediate", 2], 499),
            (["trials", 0, "slots", 0, "reference", 2], 94199),
            (["trials", 0, "slots", 1, "display", "json", 0], "L-BULK007"),
            (["trials", 1, "slots", 1, "first"], 200),
            (["trials", 1, "slots", 0, "carts"], []),
            (["trials", 3, "now", "end"], True),
            (["trials", 7, "last"], False),
            (["trials", 15, "slots", 0, "last"], 200),
        ]:
            changed = copy.deepcopy(base)
            obj = changed
            for key in fields[:-1]:
                obj = obj[key]
            obj[fields[-1]] = bad
            with self.subTest(fields=fields), self.assertRaises(Invalid):
                lab.check(changed)
