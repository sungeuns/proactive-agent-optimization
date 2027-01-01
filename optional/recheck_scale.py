"""Exact request counts for fixed, product-scoped coupon decisions. No service calls."""

import argparse
import json
import re
import subprocess
from fractions import Fraction
from pathlib import Path

from tools.sale_times import require, unique

from .fold import digest

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/recheck-scale.json"
PLAN = ROOT / "research/recheck-scale-plan.ko.md"
PIN = "01d8ce2e3eb9877d2017ad7351caaaced29d29529ad68f864bd39c881b2a8209"
SIZES = (1, 2, 5, 7, 12, 25, 50, 100)
COSTS = (1, 4, 5)
PROBE = """
const B=require('./tools/bookmark.cjs'),A=require('./tools/allowance.cjs'),R=require('./tools/recheck_rank.cjs');
const origin="https://shop.example",root=origin+"/wp-json/";
const rows=Array.from({length:101},(_,i)=>({origin,root,id:i+1,sku:"X-"+i,url:origin+"/item-"+i}));
const out={};
for (const [name,api] of Object.entries({bookmark:B,allowance:A,recheck:R})){
  const allowed=[];
  for(let n=0;n<=101;n++){
    const items=rows.slice(0,n);
    const url=api.plan(items,"b".repeat(32));
    if(url===null)continue;
    const u=new URL(url);
    if(u.origin!==origin || u.searchParams.get("include")!==items.map(x=>x.id).join(",") ||
       u.searchParams.get("per_page")!==String(n) || u.searchParams.get("orderby")!=="include")throw Error(name);
    if(name==="recheck" && !u.searchParams.get("_fields").includes("extensions.offerwatch-coverage"))throw Error(name);
    allowed.push(n);
  }
  out[name]=allowed;
}
// Additional check after planning: last eligible, all explicitly excluded, unknown.
const items=rows.slice(0,100),check="a".repeat(32),label="TEST-FIXED";
const rule={mode:"required",discount:1000,budget:20000,authorized:true,end:300};
const products=items.map(({id,sku,url})=>{
  const unit=10000+id;
  const info={id,sku,check,read:100,until:120};
  return {id,sku,permalink:url,type:"simple",is_purchasable:true,is_in_stock:true,
    is_on_backorder:false,prices:{price:String(unit),currency_code:"KRW",
    price_range:null,currency_minor_unit:0},extensions:{
     "offerwatch-allowance":{...info,profile:"KR-one-fixed-1",unit,shipping:0,flat:100,through:unit},
     "offerwatch-coverage":{...info,profile:"KR-one-public-1",label,amount:1000,applies:id===100}}};
});
const x={items,reply:{url:R.plan(items,check),status:200,rows:products},check,label,rule};
const last=R.choose(x,101);
products[99].extensions["offerwatch-coverage"].applies=false;
const none=R.choose(x,101);
delete products[0].extensions["offerwatch-coverage"];
const missing=R.choose(x,101);
console.log(JSON.stringify([out,last,none.state,missing.state]));
"""


def probe():
    run = subprocess.run(
        ["node", "-e", PROBE],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
        timeout=15,
    )
    sizes, last, none, missing = json.loads(run.stdout)
    require(last == {"state": "verify", "id": 100, "minimum": 9100, "discount": 1000})
    require(none == "outside" and missing == "hold")
    require(
        sizes == {k: list(range(1, 101)) for k in ("bookmark", "allowance", "recheck")}
    )
    text = (ROOT / "optional/woo/rest.php").read_text()
    calls = re.findall(r"""\$call\(['"]([^'"]+)['"]""", text)
    require(
        calls
        == [
            "products/$id",
            "cart",
            "cart/update-customer",
            "cart/add-item",
            "cart/apply-coupon",
        ]
    )
    return {
        "planners": list(sizes),
        "min": 1,
        "max": 100,
        "rejected": [0, 101],
        "paths": calls,
        "exercise": {"last": last, "ineligible": none, "unknown": missing},
    }


def ranks(n, k):
    """Expected number of isolated quotes through first success, or full rejection."""
    require(type(n) is type(k) is int and 0 <= k <= n <= 100)
    return {
        "first": 1 if k else n,
        "uniform": Fraction(n + 1, k + 1) if k else n,
        "block": Fraction(n - k + 2, 2) if k else n,
        "last": n - k + 1 if k else n,
    }


def common(approved, cart, *, width=100, early=False, capture=False):
    require(1 <= approved <= 100 and cart in COSTS and width in (10, 100))
    pages = (approved + width - 1) // width
    return pages + (pages + cart if early else 0) + (approved if capture else 0)


def totals(base, cart, tries, present, *, same=False):
    """One full current catalog, optional prior costs in base, fresh final success."""
    informed = base + cart * present
    return (informed if same else base + cart * tries), informed


def threshold(base, cart, goal, present):
    """Smallest deterministic number of attempts to reach a total-count ratio."""
    return ((goal - 1) * base + cart - 1) // cart + goal * int(present)


def masks():
    # All product-wise outcomes in the 12 approved / 7 within-budget example.
    sums = 0
    successes = 0
    for bits in range(128):
        first = next((i + 1 for i in range(7) if bits & (1 << i)), None)
        sums += first or 7
        successes += first is not None
    return {
        "decisions": 128,
        "trials": sums,
        "successes": successes,
        "totals": {
            str(c): [
                list(totals(128 * common(12, c, early=early), c, sums, successes))
                for early in (False, True)
            ]
            for c in COSTS
        },
    }


def scenario(cart, **settings):
    base = common(100, cart, **settings)
    return {
        "common": base,
        "first_rank_or_absent_size": {
            str(goal): [threshold(base, cart, goal, ok) for ok in (True, False)]
            for goal in (10, 100)
        },
        "last_of_100": list(totals(base, cart, 100, 1)),
        "none_of_100": list(totals(base, cart, 100, 0)),
        "same_public": list(totals(base, cart, 100, 1, same=True)),
        "same_blind": [base + cart * 100] * 2,
    }


def scale():
    rows = []
    for n in SIZES:
        for k in sorted({0, 1, (n + 9) // 10, (n + 1) // 2, n}):
            row = {"n": n, "k": k}
            for key, t in ranks(n, k).items():
                sequential, informed = totals(1, 1, t, int(k > 0))
                row[key] = str(Fraction(sequential, informed))
            rows.append(row)
    return {
        "late_one_per_cart": rows,
        "seven": masks(),
        "bounds": {
            str(c): {
                "late": scenario(c),
                "early": scenario(c, early=True),
                "split": scenario(c, width=10),
                "capture": scenario(c, capture=True),
            }
            for c in COSTS
        },
    }


def load():
    require(digest(OUT) == PIN)
    data = json.loads(OUT.read_text(), object_pairs_hook=unique)
    require(data["plan"] == digest(PLAN) and data["results"] == scale())
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    d = load()
    if args.replay:
        require(probe() == d["checks"])
    print(d["checks"])
    print(d["results"]["seven"])
    for c, rows in d["results"]["bounds"].items():
        print(c, rows["late"], rows["early"])


if __name__ == "__main__":
    main()
