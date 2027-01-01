"""Offline checks against a linear replay and the shipped two-rank reader."""

import json
import shutil
import subprocess
import unittest
from itertools import product
from pathlib import Path

from optional import clearwin_history as c

Offer = c.src.Offer


def linear(view, fee, excluded, times, cap, delay):
    # Walk forward in physical order without masks or the fast summary.
    maybes = []
    for t in times:
        q = c.judge(view.shown[2][t], 2, view.omitted[2], fee, excluded)
        maybes.append(q.bound is not None)
    selected = [None] * 7
    reference = None
    for index, t in enumerate(times):
        truth = c.oracle(view.raw[t], fee, excluded)
        if not truth or truth[0] > cap:
            continue
        if reference is None:
            reference = t
        two, three = [
            c.judge(view.shown[k][t], k, view.omitted[k], fee, excluded) for k in (2, 3)
        ]
        waits = (
            any(maybes),
            any(maybes[index:]),
            maybes[index],
            two.unknown(cap, amount_only=True),
            two.unknown(cap),
            three.bound is not None,
            three.unknown(cap),
        )
        for j, wait in enumerate(waits):
            if selected[j] is None and (t >= delay or not wait):
                selected[j] = t
    if reference is None:
        return [[0, 0, 0, 0] for _ in selected]
    return [
        [
            int(t == reference),
            int(t is not None and t > reference),
            int(t is None),
            0 if t is None else t - reference,
        ]
        for t in selected
    ]


class ClearHistory(unittest.TestCase):
    def test_equal_cost_expiry_and_code(self):
        rank = (100000, -40, 5)
        for other, unknown in (
            ((100000, -41, 20), True),
            ((100000, -39, 2), False),
            ((100000, -40, 4), True),
            ((100000, -40, 6), False),
        ):
            proof = c.Proof(rank, other)
            self.assertEqual(proof.unknown(100000), unknown)
            self.assertTrue(proof.unknown(100000, amount_only=True))
            self.assertFalse(proof.unknown(99999))
        self.assertFalse(c.Proof(None, (110000, -1, 2)).unknown(115000))

    def test_all_256_exclusions_and_nonbeneficial_totals(self):
        rows = [
            Offer(k, 0, 3 + (k % 2), amount)
            for k, amount in enumerate(
                (10000, 10000, 9000, 8000, 18000, 16000, 16000, 11000), 1
            )
        ]
        view = c.panel(rows)
        for width, fee, mask in product((2, 3), (0, 6000, 12000, 18000), range(256)):
            blocked = {i + 1 for i in range(8) if mask & (1 << i)}
            for t in (0, 3, 4):
                available = [x for x in rows if x.end > t and x.key not in blocked]
                truth = min(
                    (
                        (110000 - x.amount + fee * (x.amount > 10000), -x.end, x.key)
                        for x in available
                    ),
                    default=None,
                )
                q = c.judge(
                    view.shown[width][t], width, view.omitted[width], fee, blocked
                )
                for cap in (99000, 100000, 109999, 110000):
                    if not q.unknown(cap):
                        best = q.best if q.best and q.best[0] <= cap else None
                        self.assertEqual(
                            best,
                            truth
                            if truth and truth[0] <= cap and truth[0] < 110000
                            else None,
                        )

    def test_time_masks_against_linear_selection(self):
        for n, group, fee in product((64, 512), (0, 5, 14, 31), (6000, 12000)):
            view = c.prepare(group, n)
            blocked = set(range(2, n + 1, 2))
            bits = c.decisions(view, fee, blocked)
            for times, cap in product(
                ((0, 3, 6, 12, 24, 47), (3, 7, 11, 46), (1, 14, 21, 39, 42)),
                c.src.LIMITS,
            ):
                pair = c.possible(bits[cap], c.bitmask(times))
                report = c.summarize({pair: 1})
                for lag in c.DELAYS:
                    got = report[str(lag) if lag < 48 else "never"]
                    self.assertEqual(
                        [got[k] for k in c.METHODS],
                        linear(view, fee, blocked, times, cap, lag),
                    )

    def test_pinned_study(self):
        output = c.report()
        self.assertEqual(c.canonical(output), c.TARGET.read_bytes())
        trials = [
            z
            for sample in output["samples"].values()
            for study in sample.values()
            for z in study["cases"].values()
        ]
        self.assertEqual(len(trials), 90)
        for case in trials:
            for row in case["delay"].values():
                gain, loss, any_gain, any_loss = row["paired"]
                self.assertEqual(gain - loss, row["rank"][0] - row["now3"][0])
                self.assertEqual(any_gain - any_loss, row["now3"][2] - row["rank"][2])
        comparisons = [row for case in trials for row in case["delay"].values()]
        self.assertEqual(len(comparisons), 540)
        self.assertEqual(
            sum(x["rank"][0] >= 10 * x["horizon"][0] for x in comparisons), 36
        )
        self.assertTrue(all(x["rank"][0] < 2 * x["now"][0] for x in comparisons))
        self.assertEqual(sum(x["rank"][0] > x["now3"][0] for x in comparisons), 31)
        self.assertEqual(sum(x["rank"][0] < x["now3"][0] for x in comparisons), 63)
        main = output["samples"]["nov10"]["512"]
        self.assertEqual(
            main["cases"]["6000-even"]["delay"]["never"]["rank"][:3], [1587, 769, 7]
        )
        self.assertGreater(
            main["posthoc"]["2-1"]["rank"][0], main["posthoc"]["2-1"]["now3"][0]
        )

    @unittest.skipUnless(shutil.which("node"), "Node reader cross-check")
    def test_reader_states_and_forward_lookup(self):
        scenarios = []
        expected = []
        for n, group in product((4, 64, 512), range(32)):
            scenarios.append(c.src.offers(group, n))
            view = c.prepare(group, n)
            blocked = set(range(2, n + 1, 2))
            for fee, cap in product((0, 6000, 12000), c.src.LIMITS):
                line = []
                for t in range(48):
                    proof = c.judge(view.shown[2][t], 2, view.omitted[2], fee, blocked)
                    if proof.unknown(cap):
                        line.append("unknown")
                    elif proof.best and proof.best[0] <= cap:
                        total, expires, key = proof.best
                        line.append([f"C{key:04d}", str(total), -expires])
                    else:
                        line.append("none")
                expected.append(line)
        script = """
const clear = require('./tools/clearwin.js')
const split = require('./tools/splitfare.js')
const {scenarios,caps} = JSON.parse(require('fs').readFileSync(0,'utf8'))
const info = {currency:'KRW',price:'110000',fee:'6000',threshold:'100000',basis:'after',reserve:0}
for (const data of scenarios) {
 const raw=data.map(([k,start,end,a])=>({id:'C'+String(k).padStart(4,'0'),start,end,amount:String(a)}))
 const kept=split.retain(info,raw)
 const exclude=raw.filter((o,i)=>i%2===1).map(o=>o.id)
 for (const fee of ['0','6000','12000']) for (const cap of caps) {
  const q={fee,ceiling:String(cap),exclude,threshold:'100000',basis:'after',ready:0,until:48}
  const win=clear.compile(info,kept,raw.length,q)
  const line=[]
  for (let t=0;t<48;t++) {
   const s=win.current(t)
   line.push(s.state==='ready' ? [s.id,s.total,s.expires] : s.state)
  }
  for (let t=0;t<48;t++) {
   const found=win.next(t)
   const at=line.findIndex((v,i)=>i>=t && Array.isArray(v))
   if (at<0 ? found!==null : found.at!==at || found.id!==line[at][0]) throw Error('forward lookup')
  }
  console.log(JSON.stringify(line))
 }
}
"""
        result = subprocess.run(
            ["node", "-e", script],
            cwd=Path(__file__).resolve().parents[1],
            text=True,
            input=json.dumps({"scenarios": scenarios, "caps": c.src.LIMITS}),
            capture_output=True,
            check=True,
            timeout=30,
        )
        for index, (want, line) in enumerate(
            zip(expected, result.stdout.splitlines(), strict=True)
        ):
            self.assertEqual(want, json.loads(line), index)
