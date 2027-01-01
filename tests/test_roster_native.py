"""Merchant-side mapper, independent carts and final agent controls."""

import json
import subprocess
import unittest
from copy import deepcopy
from datetime import datetime
from unittest.mock import patch

from optional import roster_native as r


class Native(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.object(r, "shop", side_effect=AssertionError):
            cls.data = r.load()
        cls.states = cls.data["states"]
        cls.offers = cls.data["offers"]

    def test_original_identity_and_support(self):
        both = self.states["both"]
        self.assertEqual(both["source"]["include"], [25, 31])
        self.assertEqual([i for i, v in enumerate(both["carts"], 1) if v], [6, 12])
        for stage in ("email", "spent", "draft"):
            row = self.states[stage]
            self.assertTrue(row["same"])
            self.assertEqual(row["promo"], both["promo"])
            self.assertEqual(row["carts"], [None] * 12)
            self.assertEqual(row["support"], stage != "email")
        off = self.states["withdrawn"]
        self.assertTrue(off["same"])
        self.assertEqual(off["carts"], both["carts"])
        self.assertIsNone(r.projection(off, self.offers))

    def test_holds_and_paid_eligibility(self):
        result = r.report(self.data)
        for mode, n, m, wrong, without in [
            ("membership", 17, 204, 8, 1),
            ("supportedTimed", 13, 156, 4, 1),
            ("guarded", 7, 84, 0, 0),
        ]:
            row = result[mode]
            self.assertEqual(
                (row["stages"], row["checks"], row["wrong"], row["withdrawn"]),
                (n, m, wrong, without),
            )
        self.assertEqual(len(result["identical"]), 8)
        self.assertEqual(result["guarded"]["withinBudget"], 7)

    def test_no_cart_access_in_projection(self):
        for stage in ("both", "all", "last", "deny", "mixed", "overlap", "restored"):
            row = self.states[stage].copy()
            expected = [bool(c) for c in row.pop("carts")]
            for name in ("native", "mapped", "same"):
                row.pop(name)
            self.assertEqual(r.projection(row, self.offers), expected)

    def test_no_outside_values(self):
        for stage in ("plus", "unlisted"):
            row = self.states[stage]
            self.assertTrue(row["outside"])
            self.assertIsNone(row["promo"])
            self.assertIsNone(row["source"]["include"])
            self.assertIsNone(row["source"]["exclude"])
            self.assertIsNone(r.projection(row, self.offers))
        self.assertEqual(sum(self.states["plus"]["mapped"]), 1)
        self.assertEqual(sum(self.states["unlisted"]["mapped"]), 0)
        serialized = json.dumps(self.data).lower()
        for value in ("save10", "@", "gla_10", "gla_37", "l-ascii"):
            self.assertNotIn(value, serialized)

    def test_duplicate_withheld_and_wrong_scope(self):
        for key, change in (
            ("include", [25, 25]),
            ("include", [25, 99]),
            ("include", [25.0]),
            ("other", True),
            ("limited", 0),
            ("amount", "9999"),
        ):
            row = deepcopy(self.states["both"])
            row["source"][key] = change
            row["promo"] = r.expected(row["source"])
            self.assertIsNone(r.projection(row, self.offers))
        for country in ("US", None):
            offers = deepcopy(self.offers)
            offers["L-BULK012"]["feedLabel"] = country
            self.assertIsNone(r.projection(self.states["both"], offers))

    def test_timestamp_and_invalid_source(self):
        row = deepcopy(self.states["both"])
        expiry = datetime.fromisoformat(r.EXPIRES)
        self.assertIsNone(r.projection(row, self.offers, expiry))
        row["promo"]["attributes"]["promotionEffectiveTimePeriod"]["endTime"] = (
            "2030-01-02T19:02:04+09:00"
        )
        self.assertIsNone(r.projection(row, self.offers))
        row["promo"]["attributes"]["promotionEffectiveTimePeriod"]["endTime"] = (
            "bad-date"
        )
        self.assertIsNone(r.projection(row, self.offers))

    def test_amount_shipping_and_anchor_are_checked(self):
        d = deepcopy(self.data)
        d["states"]["all"]["carts"][0][1] = 0
        with self.assertRaises(ValueError):
            r.check(d)
        d = deepcopy(self.data)
        d["states"]["spent"]["same"] = False
        with self.assertRaises(ValueError):
            r.check(d)

    def test_merchant_and_agent_replay(self):
        # Quote and campaign evidence come from the lab. The clock, tags,
        # permission, prices response envelope and store origin are synthetic.
        js = """
const r=require('./tools/roster.cjs'),a=require('./tools/allowance.cjs');
const d=JSON.parse(require('fs').readFileSync(0,'utf8'));
const rates=require('./results/measured/recheck-coupon.json').rates;
const origin='https://offerwatch.invalid',root=origin+'/wp-json/';
const items=rates.map(({id,sku})=>({origin,root,id,sku,url:origin+'/product/light-'+sku.slice(-3)+'/'}));
const read=Date.parse('2026-12-27T15:15:06Z')/1000,until=read+60,label='LAB-LIGHTS';
let seq=0;const evidence={};
for (const [stage,row] of Object.entries(d.states)){
  const {approved,carts,support,country_supported,outside,promo,source}=row;
  const check=(++seq).toString(16).padStart(32,'0');
  const snapshot={support,country_supported,outside,promo,source,offers:d.offers};
  const rows=rates.map((rate,i)=>({id:rate.id,sku:rate.sku,permalink:items[i].url,
    type:'simple',prices:{price:String(rate.unit),currency_code:'KRW',currency_minor_unit:0,price_range:null},
    is_purchasable:true,is_on_backorder:false,is_in_stock:true,
    extensions:{'offerwatch-allowance':{...rate,read,until,check}}}));
  const reply={status:200,url:a.plan(items,check),rows};
  const permit={approved,origin,products:items,label,amount:10000,code:'EXAMPLE-ONLY',promotionId:'gla_16',until};
  const input={items,snapshot,check,read,reply,seq,permit};
  const p=r.run(JSON.stringify({action:'publish',input}),read);
  if(p.state==='hold'){evidence[stage]=null;continue;}
  const grant={items,label,discount:10000,budget:99000,authorized:true,end:until,check,after:seq-1};
  const choice=r.choose(grant,p.roster,read);
  const i=items.findIndex(t=>t.id===choice.id);
  const [discount,shipping,total]=carts[i];
  const cart={status:'ready',count:1,currency:'KRW',decimals:0,sku:items[i].sku,
    tax:0,coupon_applied:true,discount,shipping,total};
  const receipt={id:choice.id,check,label,seq,checked:read,cart};
  const confirmed=r.confirm(grant,p.roster,receipt,read);
  evidence[stage]={roster:p.roster,result:confirmed};
}
console.log(JSON.stringify(evidence));
"""
        p = subprocess.run(
            ["node", "-e", js],
            cwd=r.ROOT,
            input=json.dumps(self.data),
            text=True,
            capture_output=True,
            check=True,
            timeout=20,
        )
        evidence = json.loads(p.stdout)
        self.assertEqual(set(evidence), set(self.states))
        for stage, row in self.states.items():
            proof = evidence[stage]
            flags = r.projection(row, self.offers)
            if flags is None:
                self.assertIsNone(proof, stage)
                continue
            self.assertEqual(
                proof["roster"]["eligible"], [20 + i for i, v in enumerate(flags) if v]
            )
            self.assertNotRegex(
                json.dumps(proof["roster"]),
                r"EXAMPLE-ONLY|gla_|genericRedemptionCode|email|usage",
            )
            i = r.rc.winner(row["carts"]) - 1
            actual = proof["result"]
            self.assertEqual(
                (actual["state"], actual["id"], actual["total"]),
                ("matched", 20 + i, row["carts"][i][2]),
            )
