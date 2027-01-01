"""Offline schedule counterexamples and cross-checks against synthetic inputs."""

import json
import shutil
import subprocess
import unittest
from pathlib import Path

from optional import relaytime_history as r


class RelayHistory(unittest.TestCase):
    def test_threshold_boundary_and_expiry(self):
        a = r.Offer(1, 0, 3, 10000)
        b = r.Offer(2, 1, 4, 11000)
        c = r.Offer(3, 2, 3, 18000)
        self.assertEqual(
            [r.total(x, "common") for x in (a, b, c)], [100000, 105000, 98000]
        )
        self.assertEqual(r.compile_hours([a, b, c]), [[0, 2, a], [2, 3, c], [3, 4, b]])
        self.assertEqual(r.compile_hours([a, b, c], True), [[1, 2, b], [2, 3, a]])
        self.assertEqual(r.minimum([a, b, c], "fee"), a)
        self.assertEqual(r.minimum([a, b, c], 3), a)
        self.assertEqual(r.compile_hours([]), [])

    def test_every_single_exclusion_preserves_best_affordable(self):
        for k in range(32):
            offers = r.offers(k, 4)
            top = r.compile_hours(offers) + r.compile_hours(offers, True)
            for t in range(r.H):
                for excluded in range(1, 5):

                    def best(rows, excluded=excluded):
                        return min(
                            (
                                110000 - o.amount + (6000 if o.amount > 10000 else 0)
                                for o in rows
                                if o.key != excluded
                            ),
                            default=110000,
                        )

                    self.assertEqual(
                        best(o for a, b, o in top if a <= t < b),
                        best(o for o in offers if o.start <= t < o.end),
                    )

    def test_permitted_hours_wrap(self):
        hours = r.permitted(0, 22)
        self.assertIn(0, hours)
        self.assertNotIn(12, hours)
        self.assertEqual(
            tuple(t + 24 for t in hours if t < 24), tuple(t for t in hours if t >= 24)
        )

    def test_histogram_and_totals(self):
        source = r.RESULT.read_bytes()
        hist = json.loads(source)["histograms"]
        out = r.report(hist)
        self.assertEqual(r.canonical(out), source)
        s = out["samples"]["nov10"]["density"]["4"]
        self.assertEqual(s["common"]["all"]["first"], 1720)
        self.assertLess(s["common"]["all"]["bytes"], s["common"]["schedule"]["bytes"])
        self.assertEqual(s["common"]["netOnly"]["rejected"], 1052)
        self.assertEqual(s["fee"]["reprice"]["miss"], 86)
        self.assertGreater(s["restricted"]["reprice"]["miss"], 0)
        hist["nov10"][0][1] += 1
        with self.assertRaises(ValueError):
            r.report(hist)

    @unittest.skipUnless(
        shutil.which("node"), "Node needed for the product cross-check"
    )
    def test_96_published_schedules_and_backups(self):
        # Share only generated inputs, never any source archive rows.
        cases = []
        expected = []
        for n in r.SIZES:
            for group in range(32):
                rows = r.offers(group, n)
                cases.append([x.raw() for x in rows])
                first = r.slots(r.compile_hours(rows))
                second = r.slots(r.compile_hours(rows, True))
                for use_backup in (False, True):
                    payload = {"version": 1, "info": r.INFO, "slots": first}
                    if use_backup:
                        payload["second"] = second
                    expected.append(json.dumps(payload, separators=(",", ":")))
        script = """
const relay = require('./tools/relaytime.js')
const {info, cases} = JSON.parse(require('fs').readFileSync(0,'utf8'))
const {store,product,country,currency,reserve} = info
for (const row of cases) {
 const offers = row.map(([start,end,id,amount])=>({id,start,end,amount}))
 for (const backup of [false,true]) {
  const text = relay.publish(info,offers,true,backup)
  const table = relay.read(text, {store,product,country,currency,reserve})
  for (let t=0; t<48; t++) {
   const ready = info.observedAt + t*3600
   const active = offers.filter(x=>x.start<=ready && x.end>ready).map(x=>{
    const net = 110000-Number(x.amount)
    return {...x, cost:net+(net<100000 ? 6000 : 0)}
   }).sort((a,b)=>a.cost-b.cost || b.end-a.end || (a.id<b.id ? -1 : 1))
   const exclude = backup ? (active[0]?.id ?? 'absent') : undefined
   const win = active.find(x=>x.id!==exclude)
   for (const cap of [95000,98000,101000,104000,107000]) {
    const got = table.next({ready, until:ready+1, ceiling:String(cap), exclude})
    if (win && win.cost<=cap) {
     if (got?.id!==win.id || got.at!==ready || Number(got.total)!==win.cost)
       throw new Error("Incorrect candidate")
    } else if (got!==null) throw new Error("Unexpected candidate")
   }
  }
  console.log(text)
 }
}
"""
        result = subprocess.run(
            ["node", "-e", script],
            cwd=Path(__file__).resolve().parents[1],
            text=True,
            input=json.dumps({"info": r.INFO, "cases": cases}),
            capture_output=True,
            check=True,
            timeout=20,
        )
        self.assertEqual(expected, result.stdout.splitlines())
