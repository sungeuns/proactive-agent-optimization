import base64
import csv
import io
import json
import re
import subprocess
import tempfile
import unittest
import zipfile
from itertools import product
from pathlib import Path
from unittest.mock import patch

from optional import catch_renew_quietbell as study
from optional import catch_renew_quietbell_expiry as expiry
from optional import catch_renew_quietbell_kit as kit
from tools import offerwatch_renew_quietbell_compare as model
from tools import offerwatch_renew_quietbell_gate as gate

ROOT = kit.ROOT
EXAMPLES = ROOT / "examples/renew-quietbell"


class Timing(unittest.TestCase):
    def test_sample(self):
        for filename, wakes, now, timer in [
            ("sample", 38, 5, 2),
            ("stream", 197, 3, 1),
        ]:
            raw = (EXAMPLES / f"{filename}.csv").read_bytes()
            result = model.compare(raw, 100000, 2000, 300)
            self.assertEqual(result["publications"], wakes)
            for k, r in result["methods"].items():
                self.assertEqual(r["hits"], timer if k == "periodic" else now)
                self.assertEqual(r["hits"] + r["missed"], len(result["episodes"]))
            self.assertEqual(
                model.compare(
                    b"\xef\xbb\xbf" + raw.replace(b"\n", b"\r\n"), 100000, 2000, 300
                ),
                result,
            )

    def test_edges(self):
        raw = b"ms,watched,other\n0,99,1\n4,80,2\n10,80,2\n"
        for delay in (0, 4, 5, 6):
            doc = model.compare(raw, 80, 5, delay)
            self.assertEqual(doc["methods"]["periodic"]["hits"], int(delay < 5))
            self.assertEqual(doc["methods"]["entry"]["hits"], int(delay < 6))

    def test_reject(self):
        raw = b"ms,watched,other\n0,99,1\n4,80,2\n10,80,2\n"
        for bad in (
            raw.replace(b"0,99", b"1,99"),
            raw.replace(b"4,80", b"0,80"),
            raw.replace(b"4,80", b"04,80"),
            raw.replace(b"4,80", b"4, 80"),
            raw.replace(b"10,80", b"10,81"),
            raw.replace(b"99", b"0"),
            raw + b"\n",
            b"\xff",
        ):
            with self.assertRaises((ValueError, csv.Error)):
                model.compare(bad, 80, 5, 3)
        for args in [(False, 10, 1), (1, 0, 0), (10, 10, -1), (100, 10, 86400001)]:
            with self.assertRaises(ValueError):
                model.compare(raw, *args)

    def test_full_day_arithmetic(self):
        doc = model.compare(b"ms,watched,other\n0,99,\n4,80,\n86400000,80,\n", 80, 1, 0)
        self.assertEqual(doc["methods"]["periodic"]["wakes"], 86399999)
        self.assertEqual(doc["methods"]["periodic"]["hits"], 1)


class PrivateGate(unittest.TestCase):
    def setUp(self):
        self.clock = 100000
        self.tick = 120000000
        self.m = {
            "shop": "demo",
            "zone": "B",
            "block": "stock",
            "codes": ["X", "Y"],
            "until": 110000,
        }
        self.g = gate.Gate(self.m, [["X", 10], ["X", 7], ["Y", 11]])
        self.enterContext(patch.object(gate.fg, "clock", lambda: self.clock))
        self.enterContext(patch.object(gate, "us", lambda: self.tick))
        self.prev = None

    def next(self, a, b=12):
        count = 1 if self.prev is None else self.prev.revision + 1
        q = gate.fg.Quote(self.g.market, count, 99000 + count, (a, b))
        frame = gate.cast.event(q, self.prev)
        self.prev = q
        return frame

    def publish(self, a, b=12):
        self.g.ingest(self.next(a, b))
        return self.g.step(self.tick)

    def test_thresholds_and_unknown(self):
        self.assertEqual(self.publish(12), ([], []))
        self.assertEqual(self.publish(10), ([], [[0, 2]]))
        self.assertEqual(self.publish(7, None), ([], [[1, 3]]))
        self.assertEqual(self.publish(6, 8), ([], []))
        self.assertEqual(self.g.snapshot(0, 2, False)[2], 6)
        self.assertEqual(self.g.snapshot(1, 3, False)[2], 6)
        self.assertIsNone(self.g.snapshot(2, 4, False))

    def test_withdraw_once(self):
        self.publish(12)
        self.publish(9)
        self.assertTrue(self.g.snapshot(0, 2, True))
        self.assertIsNone(self.g.snapshot(0, 2, True))
        self.assertEqual(self.publish(9, 18), ([], []))
        self.assertEqual(self.publish(8), ([[0, 2]], []))
        self.assertEqual(self.publish(6), ([], [[1, 5]]))

    def test_no_replay_after_reentry(self):
        self.publish(12)
        self.publish(9)
        self.publish(12)
        self.publish(9)
        self.assertIsNone(self.g.snapshot(0, 2, True))
        self.assertEqual(self.g.snapshot(0, 4, False)[0], 4)

    def test_expiry_monotonic(self):
        self.publish(12)
        self.publish(9)
        self.g.snapshot(0, 2, True)
        self.tick += 2002000
        self.assertEqual(self.g.step(self.tick), ([[0, 2]], []))
        self.assertIsNone(self.g.snapshot(0, 2, True))

    def test_coalesced_and_partial(self):
        self.publish(15)
        packet = self.next(10) + self.next(14) + self.next(8)
        self.g.ingest(packet[:-1])
        self.assertEqual(self.g.step(self.tick), ([], []))
        self.assertIsNone(self.g.snapshot(0, 2, True))
        self.g.ingest(packet[-1:])
        self.assertEqual(self.g.step(self.tick), ([], [[0, 4]]))
        self.g.ingest(gate.cast.PING)
        self.assertEqual(self.g.step(self.tick), ([], []))

    def test_broken(self):
        frame = self.next(13)
        self.g.ingest(frame)
        with self.assertRaises(ValueError):
            self.g.ingest(frame)
        with self.assertRaises(ValueError):
            self.g.ingest(b'{"op":"stats"}\n\n')

    def test_coalesced_gold(self):
        for values in product((9, 14, None), repeat=5):
            self.prev = None
            self.g = gate.Gate(self.m, [["X", 10]])
            self.publish(values[0])
            packet = b"".join(self.next(v) for v in values[1:])
            self.g.ingest(packet)
            last = None
            for i, v in enumerate(values[1:], 1):
                if v != 9:
                    last = None
                elif values[i - 1] == 14:
                    last = i + 1
            self.assertEqual(self.g.step(self.tick)[1], [[0, last]] if last else [])

    def test_periodic_not_reoffered(self):
        self.g = gate.Gate(self.m, [["X", 10]], "periodic", 100, 20)
        self.publish(15)
        self.publish(9)
        self.assertEqual(self.g.step(self.tick + 19999), ([], []))
        self.assertEqual(self.g.step(self.tick + 20000), ([], [[0, 2]]))
        self.assertEqual(self.g.step(self.tick + 120000), ([], [[0, None]]))

    def test_no_unbounded_lists(self):
        for bad in (
            [],
            [["X", 3]] * 65,
            [["Z", 1]],
            [["X", False]],
            [["X", 3000000001]],
        ):
            with self.assertRaises(ValueError):
                gate.Gate(self.m, bad)


class Evidence(unittest.TestCase):
    def test_lab(self):
        doc = study.compute()
        self.assertEqual(doc, json.loads(study.OUT.read_bytes()))
        self.assertEqual(doc["entry"]["byRun"], [12, 12])
        self.assertEqual(doc["entry"]["candidates"], doc["all"]["candidates"])
        self.assertEqual(doc["all"]["wakes"], 1576)
        self.assertEqual(doc["drop"]["wakes"], 96)
        self.assertEqual(doc["entry"]["wakes"], 32)
        self.assertEqual(doc["entry"]["possible"], 24)
        self.assertEqual(doc["entry"]["eligible"], 32)

    def test_corrupt_trace(self):
        for item in ("miss", "wrong", "sequence", "close", "check"):
            d = study.load("first")
            r = d["runs"][3]
            if item == "miss":
                r["batches"].pop(0)
            if item == "wrong":
                r["reviews"][0]["callback"][2] = 89001
            if item == "sequence":
                r["cases"][0]["start"] += 200000
            if item == "close":
                r["cases"][0]["capture"]["closes"].pop("1")
            if item == "check":
                r["reviews"][0]["events"].pop()
            with self.assertRaises(
                (RuntimeError, ValueError, AssertionError, KeyError)
            ):
                study.inspect(r, study.ARMS[3], d["until"])

    def test_calendars(self):
        data = expiry.compute()
        self.assertEqual(data, json.loads(expiry.OUT.read_bytes()))
        for k in ("entry-html", "entry-json"):
            self.assertEqual(data[k]["shortShown"], 0)
        self.assertEqual(data["entry-blind"]["shortShown"], 8)

    def test_bundle(self):
        raw = kit.bundle()
        self.assertEqual(
            raw,
            kit.KIT.read_bytes()
            if kit.KIT.exists()
            else (ROOT / kit.KIT.name).read_bytes(),
        )
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            self.assertIsNone(z.testzip())
            raw = base64.b64decode(
                re.search(rb'const kit =\s*"([^"]+)"', z.read("실습.html"))[1],
                validate=True,
            )
            with zipfile.ZipFile(io.BytesIO(raw)) as sub:
                self.assertEqual(set(z.namelist()) - {"실습.html"}, set(sub.namelist()))
                for name in sub.namelist():
                    self.assertEqual(sub.read(name), z.read(name))

    def test_javascript_schedule(self):
        with tempfile.TemporaryDirectory() as tmp:
            policy = Path(tmp) / "deadline.cjs"
            policy.write_bytes(kit.components()["deadline.cjs"])
            subprocess.run(
                [
                    "node",
                    "-e",
                    r"""
const {calendar}=require('./deadline.cjs'),assert=require('node:assert/strict');
for(const c of [calendar('[["A",2,2000]]','json'),calendar('<table><tr><td>A</td><td>2</td><td>2000</td></tr></table>','html')]){
 assert.equal(c.duration('A',2,2300,1340),580);
 assert.equal(c.duration('A',2,2300,1341),0);
 assert.equal(c.duration('A',2,2300,0),820);
 assert.equal(c.duration('A',3,2300,0),0);
 assert.equal(c.duration('A',2,1500,1000),0);
}
for(const bad of ['[["A",2,2000],["A",2,2000]]','[["X",-2,1]]','[["A",true,1]]']){
 assert.throws(()=>calendar(bad,"json"));
}
assert.throws(()=>calendar("<table></table>extra","html"));
""",
                ],
                cwd=tmp,
                check=True,
                timeout=6,
            )
