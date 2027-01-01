"""Replay real cart records without invoking any store, gateway or external endpoint."""

import hashlib
import json
import shutil
import subprocess
import unittest
from collections import Counter
from itertools import pairwise

from optional import still_scope as lab
from tools.sale_times import Invalid

PIN = "0ee0c4bb8d34d1adcecc10c1adae1e1329dcbe5473bd6d57201b0063483fe2da"


def raw(name):
    return json.loads((lab.ROOT / "results/measured" / (name + ".json")).read_bytes())


def histories():
    for name in ("rung-store", "stamp-store", "patrol-store"):
        for shop in raw(name)["stores"]:
            for code in ("63122", "04524"):
                yield shop, code


class Scope(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = json.loads(lab.OUT.read_bytes())

    def test_five_input_hashes_and_rebuild(self):
        self.assertEqual(hashlib.sha256(lab.OUT.read_bytes()).hexdigest(), PIN)
        self.assertEqual(len(self.result["inputs"]), 5)
        self.assertEqual(lab.build(), self.result)

    def test_independent_cart_only_estimates_and_expiry(self):
        totals = Counter()
        for shop, code in histories():
            for i, (prev, after) in enumerate(pairwise(shop["carts"])):
                elapsed = shop["timing"][i + 1][code][1] - shop["timing"][i][code][0]
                for x, y in zip(prev[code], after[code], strict=True):
                    totals["pairs"] += 1
                    self.assertEqual(x[0], y[0])
                    if x[1] is None:
                        totals["unavailable"] += 1
                        continue
                    self.assertLess(elapsed, 3000)
                    if x == y:
                        totals["unchanged"] += 1
                        totals["eligible"] += int(x[2]) <= 10000
                        totals["under2s"] += elapsed < 2000
                    if x[1] == y[1] and x[3] != y[3]:
                        totals["feeOnly"] += 1
                        # Floor-based interval number, independent of the replay's ceiling.
                        if (int(x[2]) - 1) // 500 == (int(y[2]) - 1) // 500:
                            totals["band"] += 1
                            totals["bandWithin"] += max(int(x[2]), int(y[2])) <= 10000
        self.assertEqual(
            dict(totals),
            {
                "pairs": 1728,
                "unavailable": 24,
                "unchanged": 1266,
                "eligible": 168,
                "under2s": 950,
                "feeOnly": 266,
                "band": 126,
                "bandWithin": 76,
            },
        )
        runs = self.result["adjacent"]
        self.assertEqual(runs["1000"]["counts"]["tested"], 0)
        self.assertEqual(runs["2000"]["methods"]["exact"]["kept"], totals["under2s"])
        self.assertEqual(runs["3000"], runs["all"])
        self.assertEqual(runs["3000"]["methods"]["band"]["wrong"], totals["band"])
        self.assertEqual(runs["3000"]["methods"]["product"]["wrong"], totals["feeOnly"])
        self.assertEqual(
            runs["3000"]["methods"]["exact"]["keptEligible"], totals["eligible"]
        )

    def test_masked_midpoint_and_last_observation(self):
        transitions = Counter()
        for shop, code in histories():
            carts = [f[code] for f in shop["carts"]]
            for a, b, c in zip(carts, carts[1:], carts[2:], strict=False):
                for old, mid, new in zip(a, b, c, strict=True):
                    if old[2] is None:
                        continue
                    if old == new and old != mid:
                        transitions["midStock" if mid[1] is None else "midChanged"] += 1
                    if old == mid != new:
                        transitions["lastWrong"] += 1
                        transitions["stock"] += new[1] is None
                        transitions["falsePass"] += int(old[2]) <= 10000 and (
                            new[2] is None or int(new[2]) > 10000
                        )
        self.assertEqual(
            dict(transitions),
            {
                "midStock": 16,
                "midChanged": 12,
                "lastWrong": 132,
                "stock": 7,
                "falsePass": 39,
            },
        )
        modes = self.result["gap5s"]["methods"]
        self.assertEqual(modes["sellerMissMiddle"]["aba"], 28)
        self.assertEqual(modes["sellerMissMiddle"]["wrong"], 0)
        self.assertEqual(modes["sellerMissLast"]["wrong"], transitions["lastWrong"])
        self.assertEqual(modes["sellerMissLast"]["falsePass"], transitions["falsePass"])
        self.assertEqual(modes["gapRefuse"]["kept"], 0)
        self.assertEqual(modes["exact"]["aba"], 0)
        self.assertEqual(lab.last_change(["a", "b", "a", "a", "a"]), 2)

    def test_exact_deadline_wrong_zone_and_refusal(self):
        shop = raw("rung-store")["stores"][0]
        history = lab.tracks(shop)
        track = history["63122", "X34"][1:3]
        self.assertEqual([row.cart for row in track], [(9700, 300), (9700, 299)])
        self.assertTrue(lab.retain(track, "wrongZone"))
        self.assertTrue(lab.retain(track, "band"))
        self.assertFalse(lab.retain(track, "exact"))
        stable = history["04524", "X34"][1:3]
        delta = stable[1].end - stable[0].start
        self.assertEqual(lab.compare([stable], ttl=delta)["counts"]["expired"], 1)
        self.assertEqual(
            lab.compare([stable], ttl=delta + 1)["methods"]["exact"]["kept"], 1
        )
        shop["rejected"][0][3] = 503
        with self.assertRaises(Invalid):
            lab.tracks(shop)

    def test_mismatched_seller_and_controls(self):
        trial = raw("patrol-store")["stores"][0]
        trial["samples"][0][2]["zones"]["default"][0] = 0
        with self.assertRaises(Invalid):
            lab.tracks(trial)
        self.assertEqual(
            self.result["controls"],
            {"initial-repeat": 32, "repeat-outside": 32, "move-repeatMove": 32},
        )
        self.assertEqual(
            self.result["postHoc"]["feeOnly3s"],
            {"rates": 200, "threshold": 44, "class": 18, "class+rates": 4},
        )

    def test_public_price_and_html_do_not_cover_delivery(self):
        scenes = raw("bounds-store")["scenes"]["A"]
        a, b = scenes[2:4]
        self.assertEqual(a["html"]["A1"], b["html"]["A1"])
        self.assertEqual(a["products"][1], b["products"][1])
        self.assertEqual(len(a["products"][1]), 9)
        self.assertEqual([f["carts"]["A1"]["total"] for f in (a, b)], [103000, 100000])
        public = self.result["public"]
        self.assertEqual(public["productsAndHtml"]["changed"], 8)
        sets = raw("zone-sparse")["cases"]
        self.assertTrue(all(row["public"] == sets[0]["public"] for row in sets))
        count = sum(
            u != v
            for x, y in pairwise(sets)
            for u, v in zip(x["quotes"], y["quotes"], strict=True)
        )
        self.assertEqual(public["skuAndUnit"]["changed"], count)
        self.assertEqual(count, 203)

    @unittest.skipUnless(shutil.which("node"), "Node required for issuer agreement")
    def test_real_publications_match_seller_side_and_incomplete_guard(self):
        # Test the actual JSON and HTML receiver with the original cart timing.
        packets = []
        for shop, code in histories():
            frames = []
            for c, t in zip(shop["carts"], shop["timing"], strict=True):
                frames.append(
                    [
                        *t[code],
                        [
                            [sku, *[int(x) if x else None for x in values]]
                            for sku, *values in c[code]
                        ],
                    ]
                )
            packets.append([code, frames])
        script = """
        const S = require('./tools/stamp.js'), P = require('./tools/still.cjs');
        const assert = require('node:assert/strict');
        const data = JSON.parse(require('node:fs').readFileSync(0, 'utf8'));
        for (const format of ["html","json"]) {
          let n=0, kept=0;
          for (const [code,frames] of data) {
            const market = ["lab","fixed","KRW",code], until = frames.at(-1)[1]+1;
            let state = null;
            const texts = frames.map(([at,end,carts]) => {
              state = S.next(state,{market,at,until,approved:true,rows:carts.map(([s,u,t,f])=>[s,u,f])});
              return P.publish(state,1,format);
            });
            for (let i=0;i<frames.length-1;i++) {
              for(const [j,quote] of frames[i][2].entries()){
                if(quote[2] === null || quote[2]>10000) continue;
                const grant={approved:true,market,item:quote[0],grant:'trial',at:frames[0][0],until,budget:10000,keep:3000};
                const saved=P.keep({grant,text:texts[i],format,quote,checked:frames[i][0]});
                const trial={grant,saved,current:texts[i+1],head:i+2,now:frames[i+1][1]};
                assert.equal(P.review({...trial,complete:false}),'unverified');
                const result=P.review({...trial,complete:true});
                const unchanged=JSON.stringify(quote)===JSON.stringify(frames[i+1][2][j]);
                assert.equal(result,unchanged?'ready':'changed');
                n++; kept+=(result==='ready');
              }
            }
          }
          assert.deepEqual([n,kept],[406,168]);
        }
        """
        subprocess.run(
            [shutil.which("node"), "-e", script],
            input=json.dumps(packets),
            text=True,
            cwd=lab.ROOT,
            check=True,
            timeout=30,
        )


if __name__ == "__main__":
    unittest.main()
