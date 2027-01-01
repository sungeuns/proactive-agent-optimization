"""Replay existing USD documentation offers with only a synthetic expiry added."""

import argparse
import json
import subprocess
from decimal import Decimal

from . import offer_corpus as corpus
from .variant_transfer import SOURCE, UNTIL, variants

REPORT = corpus.REPORT.with_name("us-transfer.json")
AT = "2030-01-01T00:00:00Z"
CEILING = 6000


def source_texts():
    texts = list(corpus.examples(corpus.SOURCES / SOURCE))
    saved = json.loads(corpus.REPORT.read_bytes())["sources"][SOURCE]
    if corpus.summarize(texts) != saved:
        raise ValueError(
            "Variant snippet digest or counts changed. Check the source audit."
        )
    return texts


def cents(value):
    """Independent reference arithmetic with no floating point or rounding."""
    numerator, denominator = Decimal(value).as_integer_ratio()
    units, remainder = divmod(numerator * 100, denominator)
    if remainder or units < 0:
        raise ValueError("Expected a nonnegative whole number of cents")
    return units


def targets(block):
    """Resolve the documented local shipping references separately from the JS reader."""
    definitions = [
        node
        for node in corpus.objects(block)
        if node.get("@type") == "OfferShippingDetails"
    ]
    rows = []
    for item in variants(block):
        offer = item["offers"]
        if {"validThrough", "priceValidUntil"}.intersection(offer):
            raise ValueError("This comparison needs an offer with no existing expiry")
        link = offer["shippingDetails"]["@id"]
        (shipping,) = [d for d in definitions if d.get("@id") == link]
        rate = shipping["shippingRate"]
        if (
            shipping["shippingDestination"]["addressCountry"] != "US"
            or offer["priceCurrency"] != "USD"
            or rate["currency"] != "USD"
        ):
            raise ValueError("Unexpected destination or currency")
        state = offer["availability"]
        if state not in ("https://schema.org/InStock", "https://schema.org/BackOrder"):
            raise ValueError("Unexpected availability")
        price, fee = cents(offer["price"]), cents(rate["value"])
        if not price or price + fee + 1 > CEILING:
            raise ValueError(
                "The one-cent control must also fit under the same ceiling"
            )
        rows.append(
            {
                "sku": item["sku"],
                "price": price,
                "fee": fee,
                "stock": state == "https://schema.org/InStock",
            }
        )
    if not rows:
        raise ValueError("Expected at least one offered variant")
    return rows


# Preserve each original JSON string on stdin. Only aggregate counts leave Node.
RUN = r"""
const {parse, inspect} = require("./docs/offer.js");
const {replay} = require("./docs/replay-core.js");
const {trials, at, until, ceiling} = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
const check = (ok, reason) => { if (!ok) throw new Error(reason); };
function addExpiry(node) {
  if (!node || typeof node !== "object") return;
  if (node["@type"] === "Product" && node.offers) node.offers.validThrough = until;
  for (const child of Object.values(node)) addExpiry(child);
}
const rows = [];
const read = {missing_end:0, unreadable:0, matched_with_end:0, backorders:0};
for (const {raw, targets} of trials) {
  if (targets === null) {
    require("node:assert/strict").throws(() => parse(raw), {code:"json"});
    continue;
  }
  const original = parse(raw);
  const edited = structuredClone(original);
  addExpiry(edited);
  for (const {sku, price, fee, stock} of targets) {
    const before = inspect([original], sku, at, "USD");
    const after = inspect([edited], sku, at, "USD");
    const total = price + fee;
    for (const info of [before, after]) {
      check(info.price === price && info.shipping === fee && info.total === total &&
        info.stock === stock, "Unexpected commercial terms");
      check(info.issues.includes("backorder") === !stock, "Backorder mismatch");
    }
    read.missing_end += Number(before.issues.includes("end") && before.end === null);
    read.unreadable += Number(before.quote === "unreadable");
    const q = after.quote;
    check(q.sku === sku && q.currency === "USD" && q.stock === stock &&
      q.total === total && q.valid_until === 900, "Unexpected quote after adding expiry");
    read.matched_with_end++;
    read.backorders += Number(!stock);
    rows.push({id:"case-" + rows.length, sku, currency:"USD", ceiling, intent:"watch",
      until:86400, revoked_at:null, windows:stock ? [{start:0,end:900,total}] : [],
      checks:[{at:0, before:before.quote, after:q}]});
  }
}
check(rows.length && read.unreadable === rows.length && read.missing_end === rows.length,
      "Unexpected original expiry behavior");
function score(delay, cents) {
  const cases = rows.map(r => ({...r, windows:r.windows.map(w => ({...w,total:w.total+cents}))}));
  const report = replay(cases, delay);
  check(report.comparable === rows.length && report.negative === read.backorders,
        "Unexpected comparison set");
  const backorders = report.details.filter(d => !d.eligible);
  const counts = ({hit, miss, invalid, quiet}) => ({hit, miss, invalid, quiet});
  return {delay_s:delay, extra_checkout_cents:cents, before:counts(report.before),
    after:counts(report.after), gained:report.gained, invalid_created:report.invalidCreated,
    expired_in_queue:report.details.filter(d => d.after.reason === "queue").length,
    backorder_displays:backorders.filter(d => d.before.outcome !== "quiet" ||
      d.after.outcome !== "quiet").length};
}
console.log(JSON.stringify({read, trials:{
  matching:score(15,0), higher_checkout:score(15,1),
  last_second:score(899,0), exclusive_end:score(900,0)
}}));
"""


def measure(texts):
    trials = []
    skus = []
    excluded = 0
    for raw in texts:
        try:
            block = json.loads(raw, parse_float=Decimal)
        except json.JSONDecodeError:
            excluded += 1
            rows = None
        else:
            rows = targets(block)
            skus.extend(row["sku"] for row in rows)
        trials.append({"raw": raw, "targets": rows})
    payload = {"at": AT, "until": UNTIL, "ceiling": CEILING, "trials": trials}
    output = subprocess.run(
        ["node", "-e", RUN],
        input=json.dumps(payload),
        text=True,
        cwd=corpus.ROOT,
        stdout=subprocess.PIPE,
        check=True,
    )
    return {
        "snippet_sha256": corpus.summarize([t["raw"] for t in trials])[
            "snippet_sha256"
        ],
        "snippets": len(trials),
        "non_json": excluded,
        "offers": len(skus),
        "distinct_skus": len(set(skus)),
        "synthetic_checkout": True,
        "ceiling_cents": CEILING,
        **json.loads(output.stdout),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    report = measure(source_texts())
    data = (json.dumps(report, sort_keys=True, indent=2) + "\n").encode()
    if args.check:
        if not REPORT.exists() or REPORT.read_bytes() != data:
            raise SystemExit("USD transfer results changed")
    else:
        REPORT.write_bytes(data)
    print(report["read"])
