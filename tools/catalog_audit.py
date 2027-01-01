"""Count public Product readiness with and without explicit merchant policies."""

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

if __package__:
    from . import prepare_catalog as compiler
else:
    import prepare_catalog as compiler


# Preserve the ProductGroup context of an isolated variant. Never let isolation
# turn a duplicate SKU or ambiguous local ID into a successful read.
CHECK_ROWS = r"""
const reader = require("./docs/offer.js");
const {token} = require("./docs/audit-core.js").input;
const {groups, currency, at, rate} = JSON.parse(require("node:fs").readFileSync(0,"utf8"));
if (reader.instant(at) <= 0) process.exit(1);
const fixed = rate === null ? null : reader.product("test", {
  price:"1", shipping:rate, stock:true, until:at
}, currency).offers.shippingDetails.shippingRate.value;
const counts = new Map();
for (const {rows} of groups) for (const {item:{sku}} of rows)
  if (token(sku)) counts.set(sku,(counts.get(sku)||0)+1);

function deadline(o) {
  if (o?.["@type"] !== "Offer") return "unsupported_offer";
  const direct = Object.hasOwn(o,"validThrough");
  const alternate = Object.hasOwn(o,"priceValidUntil");
  if (direct && alternate) return "conflict";
  if (!direct && !alternate) return "missing";
  try {
    if (direct) {
      reader.instant(o.validThrough);
      return "valid_through";
    }
    const s = o.priceValidUntil;
    if (typeof s === "string" && /^\d{4}-\d\d-\d\d$/.test(s)) {
      reader.instant(s+"T00:00Z"); // Calendar syntax only. Never supplies a deadline.
      return "date_only";
    }
    reader.instant(s);
    return "zoned_timestamp";
  } catch { return "invalid"; }
}

function status(parent, item, offer, requiredRate) {
  if (!offer) return "blocked";
  try {
    const product = {...item,offers:offer};
    const block = parent ? {...parent,hasVariant:[product]} : product;
    const {blocks} = reader.parse(JSON.stringify({blocks:[block]}));
    const q = reader.inspect(blocks,item.sku,at,currency);
    if (!q.total || q.end <= 0 || q.issues.some(x=>x!=="expired") ||
        (requiredRate !== null && reader.major(q.shipping,currency)!==requiredRate)) return "blocked";
    return q.stock && !q.issues.length ? "available" : "unavailable";
  } catch { return "blocked"; }
}
const results = [];
for (const {parent,rows} of groups) {
  const ids = [parent, ...rows.map(r=>r.item)].flatMap(x=>x && Object.hasOwn(x,"@id") ? [x["@id"]] : []);
  const conflict = new Set(ids).size !== ids.length;
  for (const {item,before,after} of rows) {
    const problem = !token(item.sku) ? "invalid_sku" : counts.get(item.sku)>1 ? "duplicate_sku" :
      conflict ? "ambiguous_id" : null;
    const kind = deadline(item.offers);
    const missing = kind !== "unsupported_offer" && !Object.hasOwn(item.offers,"shippingDetails");
    results.push([kind,missing,problem,
      problem ? "blocked" : status(parent,item,before,null),
      problem ? "blocked" : status(parent,item,after,fixed)]);
  }
}
process.stdout.write(JSON.stringify(results));
"""


class Row(NamedTuple):
    deadline: str
    missing_shipping: bool
    identity_block: str | None
    baseline: str
    selected: str


def offer(item, currency, country, zone=None, instant=False, rate=None):
    if not isinstance(item.get("offers"), dict):
        return None
    copy = {**item, "offers": item["offers"].copy()}
    try:
        compiler.apply_policy(copy, zone, instant, rate, currency, country)
    except compiler.Invalid:
        return None
    return copy["offers"]


def audit(
    raw,
    *,
    observed_at,
    scope,
    version=1,
    through_zone=None,
    price_instant=False,
    fixed_shipping=None,
):
    if not 0 < len(raw) <= compiler.LIMIT or scope not in compiler.MARKETS:
        raise compiler.Invalid("invalid size or market")
    if (
        type(version) is not int
        or not 0 < version <= compiler.MAX_INTEGER
        or type(price_instant) is not bool
    ):
        raise compiler.Invalid("invalid revision or policy")
    if fixed_shipping is not None and (
        not isinstance(fixed_shipping, str) or not 1 <= len(fixed_shipping) <= 19
    ):
        raise compiler.Invalid("invalid fixed shipping")
    if through_zone is not None:
        compiler.zone_for(through_zone)
    currency, country = compiler.MARKETS[scope]
    data = json.loads(
        raw.decode("utf-8"),
        object_pairs_hook=compiler.unique_fields,
        parse_int=compiler.unsigned,
        parse_float=compiler.DecimalToken,
        parse_constant=compiler.DecimalToken,
    )
    groups = []
    for block in data if isinstance(data, list) else [data]:
        items = compiler.products(block)
        parent = (
            {k: v for k, v in block.items() if k != "hasVariant"}
            if block.get("@type") == "ProductGroup"
            else None
        )
        rows = []
        for item in items:
            if not isinstance(item, dict) or item.get("@type") != "Product":
                raise compiler.Invalid("expected Product rows")
            rows.append(
                {
                    "item": item,
                    "before": offer(item, currency, country),
                    "after": offer(
                        item,
                        currency,
                        country,
                        through_zone,
                        price_instant,
                        fixed_shipping,
                    ),
                }
            )
        groups.append({"parent": parent, "rows": rows})
    if not groups:
        raise compiler.Invalid("empty catalog")
    payload = {
        "groups": groups,
        "at": observed_at,
        "currency": currency,
        "rate": fixed_shipping,
    }
    check = subprocess.run(
        ["node", "-e", CHECK_ROWS],
        cwd=compiler.ROOT,
        input=json.dumps(payload).encode(),
        capture_output=True,
        timeout=15,
        check=False,
    )
    if check.returncode:
        raise compiler.Invalid("check observation time, policy and Node.js")
    rows = [Row(*values) for values in json.loads(check.stdout)]
    if len(rows) != sum(len(g["rows"]) for g in groups):
        raise compiler.Invalid("incomplete reader result")

    def scenario(statuses, **policy):
        try:
            compiler.prepare(
                raw, version=version, observed_at=observed_at, scope=scope, **policy
            )
            whole = True
        except compiler.Invalid:
            whole = False
        passed = len(rows) - statuses.count("blocked")
        if whole and passed != len(rows):
            raise compiler.Invalid("row and file validators disagree")
        return {
            "rows_passing": passed,
            "available_at_observation": statuses.count("available"),
            "whole_file_passes": whole,
        }

    declared = through_zone is not None or price_instant or fixed_shipping is not None
    before = scenario([r.baseline for r in rows])
    after = (
        scenario(
            [r.selected for r in rows],
            through_zone=through_zone,
            price_instant=price_instant,
            fixed_shipping=fixed_shipping,
        )
        if declared
        else before
    )
    kinds = (
        "valid_through",
        "date_only",
        "zoned_timestamp",
        "missing",
        "conflict",
        "invalid",
        "unsupported_offer",
    )
    return {
        "rows": len(rows),
        "deadline": {kind: sum(r.deadline == kind for r in rows) for kind in kinds},
        "missing_shipping": sum(r.missing_shipping for r in rows),
        "missing_shipping_by_deadline": {
            kind: sum(r.deadline == kind and r.missing_shipping for r in rows)
            for kind in kinds
        },
        "identity_blocks": {
            key: sum(r.identity_block == key for r in rows)
            for key in ("duplicate_sku", "invalid_sku", "ambiguous_id")
        },
        "policy_supplied": declared,
        "baseline": before,
        "selected": after,
        "gained": sum(
            r.baseline == "blocked" and r.selected != "blocked" for r in rows
        ),
        "lost": sum(r.baseline != "blocked" and r.selected == "blocked" for r in rows),
    }


class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, "Invalid arguments. See tools/catalog_audit.py --help.\n")


def main():
    parser = Parser(description=__doc__, allow_abbrev=False)
    parser.add_argument("source", help="public JSON-LD file or - for standard input")
    parser.add_argument("--observed-at", required=True, action=compiler.Once)
    parser.add_argument(
        "--scope", required=True, choices=compiler.MARKETS, action=compiler.Once
    )
    parser.add_argument(
        "--version",
        type=compiler.unsigned,
        action=compiler.Once,
        help="positive revision, default 1",
    )
    parser.add_argument("--through-zone", action=compiler.Once)
    parser.add_argument("--price-instant", action="store_true")
    parser.add_argument("--fixed-shipping", action=compiler.Once)
    args = vars(parser.parse_args())
    source = args.pop("source")
    if args["version"] is None:
        args["version"] = 1
    try:
        if source == "-":
            raw = sys.stdin.buffer.read(compiler.LIMIT + 1)
        else:
            with Path(source).open("rb") as stream:
                raw = stream.read(compiler.LIMIT + 1)
        report = audit(raw, **args)
    except (OSError, ValueError, TypeError, RecursionError, subprocess.SubprocessError):
        parser.exit(
            2,
            "Audit unavailable. Check public UTF-8 JSON, policy, observation time and Node.js.\n",
        )
    print(json.dumps(report, indent=2))
    return 0 if report["selected"]["whole_file_passes"] else 1


if __name__ == "__main__":
    sys.exit(main())
