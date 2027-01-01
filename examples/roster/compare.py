"""Compare both readers and an ascending-price reference on every 12-item subset."""

import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.roster_reader import run

PROGRAM = """
const {scenario}=require("./examples/roster/demo.cjs");
const R=require("./tools/roster.cjs");
const t=1800000000;
const {input,grant,receipt}=scenario(1,t);
const roster=R.compile(input,t);
const results=[];
for(let mask=0;mask<4096;mask++){
  roster.eligible=grant.items.filter((_,j)=>mask&(1<<j)).map(x=>x.id);
  const choice=R.choose(grant,roster,t);
  const r=structuredClone(receipt);
  const p=grant.items.findIndex(x=>x.id===choice.id);
  if(p>=0){
    r.cart.sku=grant.items[p].sku;
    r.id=choice.id;
    r.cart.total=choice.minimum;
  }
  results.push([choice,R.confirm(grant,roster,r,t)]);
}
console.log(JSON.stringify({grant,roster,receipt,results}));
"""


def compare():
    data = json.loads(
        subprocess.check_output(["node", "-e", PROGRAM], cwd=ROOT, timeout=30)
    )
    stamp = 1800000000
    doc = {k: data[k] for k in ("grant", "roster")}
    counts = Counter()
    if len(data["results"]) != 4096:
        raise ValueError("Missing subsets")
    for mask, js in enumerate(data["results"]):
        eligible = [20 + j for j in range(12) if mask & (1 << j)]
        doc["roster"]["eligible"] = eligible
        receipt = data["receipt"]
        if eligible:
            i = min(eligible)
            total = 90200 + (i - 20) * 800
            sku = f"L-BULK{i - 19:03d}"
            receipt["id"] = i
            receipt["cart"].update(sku=sku, total=total)
            choice = {"state": "verify", "id": i, "minimum": total}
            match = {
                "state": "matched",
                "sku": sku,
                "id": i,
                "total": total,
                "seq": 12,
                "until": stamp + 5,
            }
        else:
            choice = {"state": "outside"}
            match = {"state": "hold"}
        py = [
            run(json.dumps(dict(doc, action="choose")), stamp),
            run(json.dumps(dict(doc, action="confirm", receipt=receipt)), stamp),
        ]
        if js != py or py != [choice, match]:
            raise ValueError(f"Unexpected decision for subset {mask}")
        counts[match["state"]] += 1
    return dict(counts)


if __name__ == "__main__":
    print(compare())
