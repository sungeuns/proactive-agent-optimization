"""Extract a candidate from the controlled discovery responses. No access to Woo."""

import json
import re
from html.parser import HTMLParser

POLLS = ("html", "markup", "list", "flag", "filter", "max")
PUSH = ("action", "timer")
MODES = POLLS + PUSH
SKU = "UTC"
CEILING = 100000
COUPON = 10000


class Price(HTMLParser):
    def __init__(self):
        super().__init__()
        self.deleted = self.price = self.script = False
        self.bdi = []
        self.blocks = []

    def handle_starttag(self, tag, attrs):
        if tag == "del":
            self.deleted = True
        if tag == "bdi" and not self.deleted:
            self.price = True
            self.bdi.append("")
        if tag == "script" and dict(attrs).get("type") == "application/ld+json":
            self.script = True
            self.blocks.append("")

    def handle_endtag(self, tag):
        if tag == "bdi":
            self.price = False
        if tag == "del":
            self.deleted = False
        if tag == "script":
            self.script = False

    def handle_data(self, data):
        if self.price:
            self.bdi[-1] += data
        if self.script:
            self.blocks[-1] += data


def page(document, structured):
    parser = Price()
    parser.feed(document)
    parser.close()
    if len(parser.bdi) != 1 or not re.fullmatch(
        r"[1-9]\d{0,2}(,\d{3})*₩", parser.bdi[0]
    ):
        raise ValueError("Unexpected price template")
    price = int(parser.bdi[0][:-1].replace(",", ""))
    if len(parser.blocks) != int(structured):
        raise ValueError("Unexpected native blocks")
    if structured:
        obj = json.loads(parser.blocks[0])
        (offer,) = obj["offers"]
        if (
            obj["sku"] != SKU
            or offer["@type"] != "Offer"
            or offer["priceCurrency"] != "KRW"
            or offer["price"] != str(price)
        ):
            raise ValueError("Inconsistent product evidence")
        price = int(offer["price"])
    return price


def hint(mode, data):
    if mode in PUSH:
        return data == [SKU]
    if mode in ("html", "markup"):
        return page(data["document"], mode == "markup")
    if (
        not isinstance(data, list)
        or len(data) > 3
        or len({r["sku"] for r in data}) != len(data)
    ):
        raise ValueError("Bad collection")
    target = [r for r in data if r["sku"] == SKU]
    if mode in ("filter", "max"):
        return bool(target)
    (row,) = target
    if mode == "list" and re.fullmatch("[1-9][0-9]{0,7}", row["prices"]["price"]):
        return int(row["prices"]["price"])
    if mode == "flag" and type(row["on_sale"]) is bool:
        return row["on_sale"]
    raise ValueError("Unsupported SKU hint")


def candidate(value):
    # The only allowed coupon is fixed at enrollment. Shipping cannot be negative.
    return value is True or type(value) is int and 0 < value <= CEILING + COUPON


def price_of(cart, *, sku=SKU):
    if (
        cart.get("status") != "ready"
        or cart.get("sku") != sku
        or cart.get("count") != 1
        or cart.get("currency") != "KRW"
        or cart.get("decimals") != 0
        or cart.get("coupon_applied") is not True
        or cart.get("discount") != COUPON
        or type(cart.get("total")) is not int
        or cart["total"] <= 0
    ):
        return None
    return cart["total"]
