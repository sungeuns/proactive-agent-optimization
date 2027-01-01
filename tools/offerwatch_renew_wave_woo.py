"""Turn an authorized batch of successful, anonymous Woo Store API guest carts into local evidence."""

import argparse
import json
import re
import sys
from pathlib import Path

HEADER = "shop,zone,revision,sku,available,total"
LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
LIMIT = 2_097_152
ERROR = "매장·구역·판번호와 서로 다른 단품의 익명 원화 장바구니 4~128개를 확인하세요."


def need(ok):
    if not ok:
        raise ValueError(ERROR)


def unique(pairs):
    obj = dict(pairs)
    need(len(obj) == len(pairs))
    return obj


def invalid(_):
    raise ValueError(ERROR)


def one(values):
    need(type(values) is list and len(values) == 1 and type(values[0]) is dict)
    return values[0]


def integer(n):
    need(type(n) is int and 0 <= n <= 9_007_199_254_740_991)
    return n


def money(raw):
    need(type(raw) is str and re.fullmatch(r"0|[1-9][0-9]{0,8}", raw))
    return int(raw)


def krw(obj):
    need(obj["currency_code"] == "KRW" and integer(obj["currency_minor_unit"]) == 0)
    return obj


def anonymous(address, zone):
    need(address["postcode"] == zone and address["country"] == "KR")
    need(all(v == "" for k, v in address.items() if k not in ("postcode", "country")))


def shipping(cart, item, zone):
    need(cart["needs_shipping"] is True and cart["has_calculated_shipping"] is True)
    anonymous(cart["shipping_address"], zone)
    if "billing_address" in cart:
        anonymous(cart["billing_address"], zone)
    package = one(cart["shipping_rates"])
    anonymous(package["destination"], zone)
    packed = one(package["items"])
    need(packed["key"] == item["key"] and integer(packed["quantity"]) == 1)
    # A second delivery option needs a policy that this six-column CSV cannot express.
    rate = krw(one(package["shipping_rates"]))
    need(rate["selected"] is True and rate["taxes"] == "0")
    cost = money(rate["price"])
    need(
        rate["method_id"] == "flat_rate"
        or (rate["method_id"] == "free_shipping" and cost == 0)
    )
    return cost


def project(cart, zone):
    need(type(cart) is dict and not {"code", "error", "status"} & set(cart))
    need(
        cart["errors"] == []
        and cart["coupons"] == []
        and integer(cart["items_count"]) == 1
    )
    item = one(cart["items"])
    sku = item["sku"]
    product = integer(item["id"])
    need(product > 0 and type(sku) is str and LABEL.fullmatch(sku))
    need(type(item["key"]) is str and item["key"] and item["type"] == "simple")
    need(item.get("parent_item_key") is None and item["variation"] == [])
    need(item.get("item_data", []) == [] and integer(item["quantity"]) == 1)
    need(item["backorders_allowed"] is False and item["show_backorder_badge"] is False)
    need(
        item.get("is_in_stock", True) is True
        and item.get("is_purchasable", True) is True
    )
    low = item.get("low_stock_remaining")
    need(low is None or integer(low) >= 1)
    limits = item["quantity_limits"]
    need(
        integer(limits["minimum"]) == integer(limits["multiple_of"]) == 1
        and integer(limits["maximum"]) >= 1
    )
    unit = money(krw(item["prices"])["price"])
    line = krw(item["totals"])
    need(unit > 0 and money(line["line_subtotal"]) == money(line["line_total"]) == unit)
    need(line["line_subtotal_tax"] == line["line_total_tax"] == "0")
    delivery = shipping(cart, item, zone)
    fees = cart["fees"]
    need(type(fees) is list)
    fee_sum = 0
    for fee in fees:
        t = krw(fee["totals"])
        need(t["total_tax"] == "0")
        fee_sum += money(t["total"])
    totals = krw(cart["totals"])
    need(totals["tax_lines"] == [])
    for k in (
        "items_tax",
        "fees_tax",
        "discount",
        "discount_tax",
        "shipping_tax",
        "tax",
    ):
        need(totals["total_" + k] == "0")
    need(
        money(totals["total_items"]) == unit
        and money(totals["total_shipping"]) == delivery
    )
    need(money(totals["total_fees"]) == fee_sum)
    total = money(totals["total_price"])
    need(unit + delivery + fee_sum == total)
    return sku, product, total


def convert(shop, zone, revision, bodies):
    need(
        LABEL.fullmatch(shop)
        and LABEL.fullmatch(revision)
        and re.fullmatch(r"[0-9]{5}", zone)
    )
    rows = [HEADER]
    products = set()
    seen = set()
    for raw in bodies:
        need(len(seen) < 128 and type(raw) is bytes and 0 < len(raw) <= LIMIT)
        try:
            obj = json.loads(
                raw.decode("utf8"), object_pairs_hook=unique, parse_constant=invalid
            )
            sku, product, total = project(obj, zone)
        except (KeyError, TypeError, ValueError, RecursionError, AttributeError):
            raise ValueError(ERROR) from None
        need(sku.lower() not in seen and product not in products)
        seen.add(sku.lower())
        products.add(product)
        rows.append(f"{shop},{zone},{revision},{sku},1,{total}")
    need(4 <= len(seen) <= 128)
    return ("\n".join(rows) + "\n").encode("ascii")


def examples():
    """Minimal synthetic response bodies for a four-item offline demonstration."""
    currency = {"currency_code": "KRW", "currency_minor_unit": 0}
    zone = {"country": "KR", "postcode": "04524"}
    docs = {}
    for n, name in enumerate(("one", "two", "three", "four")):
        key = "example-" + name
        item = {
            "key": key,
            "id": 101 + n,
            "sku": "OW-" + "ABCD"[n],
            "type": "simple",
            "variation": [],
            "quantity": 1,
            "backorders_allowed": False,
            "show_backorder_badge": False,
            "quantity_limits": {"minimum": 1, "maximum": 2, "multiple_of": 1},
            "prices": currency | {"price": "96000"},
            "totals": currency
            | {
                "line_subtotal": "96000",
                "line_total": "96000",
                "line_subtotal_tax": "0",
                "line_total_tax": "0",
            },
        }
        cart = {
            "items_count": 1,
            "items": [item],
            "errors": [],
            "fees": [],
            "coupons": [],
            "needs_shipping": True,
            "has_calculated_shipping": True,
            "shipping_address": zone,
            "shipping_rates": [
                {
                    "destination": zone,
                    "items": [{"key": key, "quantity": 1}],
                    "shipping_rates": [
                        currency
                        | {
                            "method_id": "flat_rate",
                            "selected": True,
                            "price": "4000",
                            "taxes": "0",
                        }
                    ],
                }
            ],
            "totals": currency
            | {
                "total_items": "96000",
                "total_items_tax": "0",
                "total_fees": "0",
                "total_fees_tax": "0",
                "total_discount": "0",
                "total_discount_tax": "0",
                "total_shipping": "4000",
                "total_shipping_tax": "0",
                "total_tax": "0",
                "total_price": "100000",
                "tax_lines": [],
            },
        }
        docs[name + ".json"] = (json.dumps(cart, indent=2) + "\n").encode()
    return docs


def read(path):
    need(path.is_file() and not path.is_symlink())
    with path.open("rb") as f:
        return f.read(LIMIT + 1)


class Parser(argparse.ArgumentParser):
    def error(self, message):
        # Never include paths, tokens, customer fields or offending JSON in CLI errors.
        self.exit(2, ERROR + "\n")


def main():
    p = Parser(description=__doc__, allow_abbrev=False)
    for flag in ("--shop", "--zone", "--revision"):
        p.add_argument(flag, action="append", required=True)
    p.add_argument("files", type=Path, nargs="+")
    a = p.parse_args()
    try:
        need(
            4 <= len(a.files) <= 128
            and len(a.shop) == len(a.zone) == len(a.revision) == 1
        )
        raw = convert(a.shop[0], a.zone[0], a.revision[0], map(read, a.files))
    except (ValueError, OSError):
        p.error(ERROR)
    sys.stdout.buffer.write(raw)


if __name__ == "__main__":
    main()
