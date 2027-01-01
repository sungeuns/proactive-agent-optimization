"""Check the seller's domestic one-item prices against independently observed carts."""

import argparse
import json
import re
import sys
from pathlib import Path

if __package__:
    from . import lantern_terms as terms
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import lantern_terms as terms


def number(value):
    terms.valid(re.fullmatch(r"0|[1-9][0-9]{0,8}", value))
    return terms.natural(int(value))


def preview(raw):
    terms.valid(type(raw) is bytes and 0 < len(raw) <= 500000)
    lines = raw.decode("utf-8-sig").replace("\r\n", "\n").removesuffix("\n").split("\n")
    terms.valid(2 <= len(lines) <= 5001)
    terms.valid(lines[0] == "sku,unit,fee,minimum,cart_shipping,cart_total")
    seen = set()
    for line in lines[1:]:
        values = line.split(",")
        terms.valid(len(values) == 6)
        sku = values.pop(0)
        terms.valid(
            re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,39}", sku) and sku not in seen
        )
        seen.add(sku)
        unit, fee, minimum, observed, total = map(number, values)
        actual = terms.charge(unit, fee, minimum)
        if actual != observed or unit + actual != total:
            yield {"sku": sku, "action": "hold"}
            continue
        body = terms.block(actual, minimum if fee else None, "attr", approved=True)
        yield {
            "sku": sku,
            "action": "ready",
            "html": body,
            "shippingDetails": terms.shipping_details(actual),
        }


def prepare(raw, domain, *, approved=False):
    terms.valid(approved is True)
    records = list(preview(raw))
    terms.valid(all(item["action"] == "ready" for item in records))
    return {
        "pricebuddy.json": terms.encode(terms.store(domain, "attr")) + b"\n",
        "seller.json": terms.encode(records) + b"\n",
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("csv", type=Path)
    p.add_argument("--domain")
    p.add_argument("--output", type=Path)
    p.add_argument("--approved", action="store_true")
    args = p.parse_args()
    try:
        terms.valid(args.csv.is_file() and not args.csv.is_symlink())
        with args.csv.open("rb") as source:
            raw = source.read(500001)
        records = list(preview(raw))
        rejected = [i["sku"] for i in records if i["action"] == "hold"]
        if args.output or args.domain or args.approved:
            terms.valid(args.output is not None and not rejected)
            files = prepare(raw, args.domain, approved=args.approved)
            args.output.mkdir(mode=0o700, exist_ok=False)
            for name, value in files.items():
                with (args.output / name).open("xb") as f:
                    f.write(value)
        print(
            json.dumps(
                {
                    "checked": len(records),
                    "hold": rejected,
                    "created": bool(args.output),
                }
            )
        )
        return int(bool(rejected))
    except (OSError, ValueError):
        p.error(
            "Check the domestic rates, cart totals, domain, approval and new directory."
        )


if __name__ == "__main__":
    raise SystemExit(main())
