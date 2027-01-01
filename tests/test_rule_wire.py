"""Offline archive and decoder tests. No ports are opened."""

import json
import subprocess
import unittest
from copy import deepcopy

from optional import rule_wire as lab
from tools.basket_choice import estimate


class RuleWire(unittest.TestCase):
    def test_archive(self):
        totals = [0, 0, 0]
        for stage in ("main", "follow", "large"):
            path, _, _ = lab.plan(stage)
            report = lab.verify(json.loads(path.read_bytes()), stage)
            for r in report["profiles"].values():
                for m in r["methods"].values():
                    totals[0] += 1
                    totals[1] += m["requests"]
                    totals[2] += m["products"]
        self.assertEqual(totals, [204, 5415, 27842630])

    def test_archive_drift(self):
        report = json.loads(lab.REPORT.read_bytes())
        for field in ("empty", "requests", "cold", "full", "products", "unknown"):
            damaged = deepcopy(report)
            damaged["profiles"]["resume"]["methods"]["groups"][field] += 1
            with self.assertRaises(ValueError):
                lab.verify(damaged)
        report["profiles"]["move"]["work"]["missed"] += 1
        with self.assertRaises(ValueError):
            lab.verify(report)

    def test_rejoin_and_idle(self):
        data = json.loads(lab.REPORT.read_bytes())["profiles"]
        self.assertEqual(data["quiet"]["methods"]["split"]["empty"], 48)
        for method in ("affected", "column", "groups"):
            idle = data["quiet"]["methods"][method]
            self.assertEqual((idle["empty"], idle["warm_body"]), (24, 0))
            resume = data["resume"]["methods"][method]
            self.assertEqual(
                (resume["reads"], resume["full"], resume["patch"]), (20, 3, 17)
            )

    def test_stale_scope_and_basket(self):
        trace = lab.make(*lab.SPECS["move"])
        ref = lab.expected(trace)
        self.assertEqual(
            (ref["stale_map"], ref["missed"], ref["extra"]), (3762, 769, 1036)
        )
        self.assertEqual((ref["unknown"], ref["unsafe_guess"]), (546, 220))
        self.assertIsNone(lab.potential(100000, None, []))
        for phase in (0, 1):
            minimum, fee, before = terms = lab.terms(1, phase)
            rule = {"minimum": minimum, "fee": fee, "before_coupon": before}
            for price in (100000, 100001, 110000, 110001):
                self.assertEqual(
                    lab.potential(price, 0, [terms]),
                    estimate(price, 10000, rule)["use"] <= 100000,
                )

    def test_patches_and_rejected_mixed_generations(self):
        trace = lab.make(256, 8, "mix")
        trace["ticks"][0]["rules"][0][1][1] += 123
        # Replay changed membership, unknowns and mixed price/rule revisions.
        subprocess.run(
            [
                "node",
                "-e",
                """
const {reconstruct,patch,snapshots,expanded}=require(process.argv[1]);
const assert=require("node:assert/strict");
const trace=JSON.parse(require("node:fs").readFileSync(0,"utf8"));
let prev;
for (const doc of snapshots(trace)) {
  if (prev) {
    for (const method of ["affected","column","groups","runs","blocks"]) {
      const zipped=patch(prev, doc, method);
      const body=JSON.parse(require("node:zlib").gunzipSync(zipped));
      const reply={tick:doc.tick,base:prev.tick,body};
      assert.deepEqual(reconstruct(method,[reply],prev,doc.tick),doc.flat);
      assert.throws(()=>reconstruct(method,[reply],doc,doc.tick));
    }
  }
  prev=doc;
}
assert.throws(()=>expanded([["sku",50,1]],[[50,1,true]]));
assert.throws(()=>reconstruct("split",[{tick:2,body:[]},{tick:1,body:[]}],null,2));
const a=[50,1,true], b=[50,1,false];
const prior={tick:1,flat:[["a",50,0,a],["b",50,1,b],["c",55,0,a]]};
function unpack(tag,packet) {
  return reconstruct("runs",[{tick:2,base:1,body:[[],tag,packet]}],prior,2).map(x=>x[3]);
}
assert.deepEqual(unpack(0,[[1,a]]),[a,a,a]);
assert.deepEqual(unpack(1,[a,b,b]),[a,b,b]);
assert.deepEqual(unpack(2,[[2,b],[3,a]]),[b,b,a]);
assert.deepEqual(unpack(3,a),[a,a,a]);
assert.deepEqual(unpack(4,"05"),[b,b,b]);
for (const [tag,p] of [[1,[b]],[2,[[1,a],[1,b]]],[2,[[2,a]]],[4,"05x"],[5,"05"]])
  assert.throws(()=>unpack(tag,p));
""",
                str(lab.NODE),
            ],
            input=json.dumps(trace).encode(),
            check=True,
            timeout=20,
        )

    def test_server_snapshot_matches_independent_reader_after_gaps(self):
        trace = lab.make(64, 8, "resume")
        expected = [
            [
                tick,
                [
                    [sku, price, g, None if g is None else rules[g]]
                    for sku, price, g in items
                ],
            ]
            for tick, items, rules in lab.snapshots(trace)
        ]
        result = subprocess.run(
            [
                "node",
                "-e",
                """
const {snapshots}=require(process.argv[1]);
const trace=JSON.parse(require("node:fs").readFileSync(0,"utf8"));
console.log(JSON.stringify(Array.from(snapshots(trace),doc=>[doc.tick,doc.flat])));
""",
                str(lab.NODE),
            ],
            input=json.dumps(trace).encode(),
            stdout=subprocess.PIPE,
            check=True,
            timeout=20,
        )
        self.assertEqual(json.loads(result.stdout), expected)

    def test_documented_large_table(self):
        lines = (
            (lab.REPORT.parents[1] / "research/rule-wire.ko.md")
            .read_text()
            .splitlines()
        )
        data = json.loads(lab.LARGE.read_bytes())["profiles"]
        for name, profile in data.items():
            a, b = [profile["methods"][method] for method in lab.BIG_METHODS]
            row = f"| `{name}` | {a['warm']:,} | {b['warm']:,} | {a['warm'] / b['warm']:.2f} | {(a['cold'] + a['warm']) / (b['cold'] + b['warm']):.2f} |"
            self.assertIn(row, lines)
