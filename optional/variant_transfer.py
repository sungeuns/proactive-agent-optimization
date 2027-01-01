"""Exercise the local JS offer reader on the saved Google variant example shapes."""

import argparse
import json
import subprocess
from copy import deepcopy

from . import offer_corpus as corpus

SOURCE = "product-variants.html"
REPORT = corpus.REPORT.with_name("variant-transfer.json")
UNTIL = "2030-01-01T00:15:00Z"
ITEM = 680000
FEE = 20000


def source_blocks():
    snippets = list(corpus.examples(corpus.SOURCES / SOURCE))
    saved = json.loads(corpus.REPORT.read_bytes())["sources"][SOURCE]
    if corpus.summarize(snippets) != saved:
        raise ValueError("The variant examples changed. Check the source corpus first.")
    for text in snippets:
        try:
            yield json.loads(text)
        except json.JSONDecodeError:
            # The corpus report includes the three abbreviated examples.
            continue


def variants(block):
    return [
        node
        for node in corpus.objects(block)
        if node.get("@type") == "Product" and "offers" in node
    ]


def normalized(block, until=UNTIL):
    """Change commercial terms only. Keep identifiers, references and stock intact."""
    result = deepcopy(block)
    for index, product in enumerate(variants(result)):
        offer = product["offers"]
        offer["price"] = str(ITEM + index)
        offer["priceCurrency"] = "KRW"
        if until is not None:
            offer["validThrough"] = until
    for node in result:
        if node["@type"] == "OfferShippingDetails":
            node["shippingDestination"]["addressCountry"] = "KR"
            node["shippingRate"].update(value=str(FEE), currency="KRW")
        if node["@type"] == "MerchantReturnPolicy":
            for key in ("applicableCountry", "returnPolicyCountry"):
                if key in node:
                    node[key] = "KR"
    return result


def conditions(block):
    yield "original", block
    yield "no_expiry", normalized(block, until=None)
    complete = normalized(block)
    yield "normalized", complete
    shipping = next(n for n in complete if n["@type"] == "OfferShippingDetails")
    yield "missing_definition", [node for node in complete if node is not shipping]
    inline_only = deepcopy(complete)
    for p in variants(inline_only):
        if set(p["offers"]["shippingDetails"]) == {"@id"}:
            del p["offers"]["shippingDetails"]
    yield "inline_only", inline_only
    swapped = deepcopy(complete)
    policy = next(n for n in swapped if n["@type"] == "MerchantReturnPolicy")
    for p in variants(swapped):
        p["offers"]["shippingDetails"]["@id"] = policy["@id"]
    yield "wrong_type", swapped
    conflict = deepcopy(shipping)
    conflict["shippingRate"]["value"] = "0"
    yield "duplicate_first", [conflict, *complete]
    yield "duplicate_last", [*complete, conflict]


# The real reader and the actual replay scorer run together in one offline process.
# Source text, example URLs, SKUs and extracted quotes stay off stdout.
RUN = r"""
const {inspect, parse} = require("./docs/offer.js");
const {replay} = require("./docs/replay-core.js");
const trials = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
const counts = {};
for (const {arm, block, targets} of trials) {
  const input = arm === "original" ? [block] : parse(JSON.stringify([block]));
  const row = counts[arm] ??= {
    examined:0, rejected:0, unreadable:0, unknownTotal:0, priced:0,
    backorders:0, validDisplays:0, invalidDisplays:0, backorderDisplays:0
  };
  for (const {sku, total, stock} of targets) {
    row.examined++;
    let result;
    try {
      result = inspect(input, sku, "2030-01-01T00:00:00Z");
    } catch (error) {
      if (["normalized", "inline_only", "no_expiry"].includes(arm)) throw error;
      const expected = arm === "original" ? ["amount", "scope"] : ["reference"];
      if (!expected.includes(error.code)) throw error;
      row.rejected++;
      continue;
    }
    const q = result.quote;
    if (q === "unreadable") {
      if (arm !== "no_expiry" || !result.issues.includes("end")) throw new Error("Missing term");
      row.unreadable++;
      continue;
    }
    if (q.sku !== sku || q.currency !== "KRW" || q.stock !== stock || q.valid_until !== 900)
      throw new Error("Incorrect quote");
    if (arm === "inline_only" && q.total === null) row.unknownTotal++;
    else if (arm === "normalized" && q.total === total) row.priced++;
    else throw new Error("Unexpected price");
    if (!stock) {
      if (!result.issues.includes("backorder")) throw new Error("Missing backorder reason");
      row.backorders++;
    }
    const report = replay([{
      id:"watch", sku, currency:"KRW", ceiling:710000, intent:"watch",
      until:900, revoked_at:null, windows:stock ? [{start:0,end:900,total}] : [],
      checks:[{at:0,before:"unreadable",after:q}]
    }], 15);
    const shouldDisplay = stock && arm === "normalized";
    if (report.after.hit !== Number(shouldDisplay) || report.after.invalid || report.unknown)
      throw new Error("Unexpected simulated display");
    row.validDisplays += report.after.hit;
    row.invalidDisplays += report.after.invalid;
    if (!stock) row.backorderDisplays += report.after.hit + report.after.invalid;
  }
}
console.log(JSON.stringify(counts));
"""


def measure(blocks):
    trials = []
    inline = 0
    for block in blocks:
        targets = []
        for index, product in enumerate(variants(block)):
            offer = product["offers"]
            state = offer["availability"]
            if state not in ("https://schema.org/InStock", "https://schema.org/BackOrder"):
                raise ValueError("Unexpected availability")
            details = offer["shippingDetails"]
            inline += "shippingDestination" in details and "shippingRate" in details
            targets.append(
                {
                    "sku": product["sku"],
                    "total": 700000 + index,
                    "stock": state == "https://schema.org/InStock",
                }
            )
        for arm, document in conditions(block):
            trials.append({"arm": arm, "block": document, "targets": targets})
    output = subprocess.run(
        ["node", "-e", RUN],
        input=json.dumps(trials),
        text=True,
        cwd=corpus.ROOT,
        stdout=subprocess.PIPE,
        check=True,
    )
    return {
        "blocks": len(blocks),
        "inline_shipping_pairs": inline,
        "arms": json.loads(output.stdout),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    result = measure(list(source_blocks()))
    data = (json.dumps(result, sort_keys=True, indent=2) + "\n").encode()
    if args.check:
        if not REPORT.exists() or REPORT.read_bytes() != data:
            raise SystemExit("Variant transfer results changed")
    else:
        REPORT.write_bytes(data)
    print(result["arms"]["normalized"])
