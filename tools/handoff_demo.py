"""Synthetic three-product shop. Run the same guest cart and offer decoders offline."""

import html
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tools import handoff as h

p, c = h.p, h.c
BASE = 1900000000
T = BASE * 1000
FREE = (0, 0, 0)
FIRST = (2200, 0, 0)
ALL = (2200, 2200, 2200)
TWO = (2200, 2200, 0)
PRICE = "price"
OUT = "out"
WATCH = [[i, "LEAD-" + chr(i + 55), 100000] for i in (10, 11, 12)]
POLICY = {
    "origin": c.LAB,
    "watch": WATCH,
    "lead": 6,
    "times": [BASE],
    "until": BASE + 60,
    "shipping": 2500,
}
MONEY = {"currency_code": "KRW", "currency_minor_unit": 0}
ADDRESS = {"country": "KR", "postcode": "04524"}


def markup(n):
    return f'<span class="woocommerce-Price-amount amount">{n:,}<span class="woocommerce-Price-currencySymbol" dir="auto">&#8361;</span></span>'


class Shop:
    def __init__(
        self,
        before=FIRST,
        after=FREE,
        edit=2500,
        delays=(400, 300, 400, 400, 400),
        end=11,
    ):
        self.before, self.after, self.edit = before, after, edit
        self.delays = delays
        self.traffic = []
        self.now = 0
        self.pick = None
        self.end = end
        self.starts = []

    def state(self):
        return self.before if self.now < self.edit else self.after

    def info(self, i):
        state = self.state()
        return {
            "product": i,
            "sku": WATCH[i - 10][1],
            "unit": 99500 if state == PRICE else 97500,
            "regular_at": BASE - 3,
            "end": BASE + self.end,
            "instance": f"11223344-5566-4788-8999-0123456789{i}",
            "read": BASE + self.now // 1000,
        }

    def charge(self, i):
        state = self.state()
        return 0 if state in (OUT, PRICE) else state[i - 10]

    def panel(self):
        return {
            p.FIELD: {
                "offers": []
                if self.state() == OUT
                else [self.info(i) | {"packing": self.charge(i)} for i in (10, 11, 12)]
            }
        }

    def product(self, i):
        offer = self.info(i)
        unit = offer["unit"]
        fee = self.charge(i)
        tag = (
            f'<del aria-hidden="true">{markup(125000)}</del> '
            '<span class="screen-reader-text">Original price was: 125,000&#8361;.</span>'
            f'<ins aria-hidden="true">{markup(unit)}</ins>'
            f'<span class="screen-reader-text">Current price is: {unit:,}&#8361;.</span>'
        )
        if self.state() == OUT:
            ext = {p.b.FIELD: [], p.FIELD: []}
        else:
            ext = {p.b.FIELD: offer, p.FIELD: {"packing": fee}}
            tag += f'<data class="offerwatch-next" hidden value="{html.escape(c.compact(offer).decode())}"></data>'
            tag += f'<small class="ow-pack">비회원 1개 포장비 {fee:,}원</small>'
        return {
            "id": i,
            "sku": offer["sku"],
            "prices": MONEY
            | {"price": str(unit), "sale_price": str(unit), "regular_price": "125000"},
            "price_html": tag,
            "on_sale": True,
            "extensions": ext,
        }

    def body(self, blank=False):
        address = {"country": "KR", "postcode": ""} if blank else ADDRESS
        data = {
            "items": [],
            "coupons": [],
            "errors": [],
            "billing_address": address,
            "shipping_address": address,
        }
        if not blank:
            data["extensions"] = self.panel()
        if self.pick is None:
            return data
        i = self.pick
        unit = self.info(i)["unit"]
        fee = self.charge(i)
        if self.state() == OUT:
            data["errors"] = [{"code": "woocommerce_rest_product_out_of_stock"}]
        item = {
            "id": i,
            "sku": WATCH[i - 10][1],
            "quantity": 1,
            "type": "simple",
            "variation": [],
            "backorders_allowed": False,
            "totals": MONEY | {"line_total": str(unit)},
            "prices": MONEY | {"price": str(unit)},
            "extensions": {p.b.FIELD: self.info(i)},
            "quantity_limits": {"minimum": 1, "maximum": 1, "multiple_of": 1},
            "low_stock_remaining": 1,
            "item_data": [],
            "show_backorder_badge": False,
        }
        rate = MONEY | {
            "taxes": "0",
            "selected": True,
            "price": "2500",
            "method_id": "flat_rate",
        }
        totals = MONEY | {
            "total_" + k: "0"
            for k in (
                "fees_tax",
                "tax",
                "discount",
                "items_tax",
                "shipping_tax",
                "discount_tax",
            )
        }
        totals.update(
            total_items=str(unit),
            total_shipping="2500",
            total_fees=str(fee),
            total_price=str(unit + fee + 2500),
        )
        return data | {
            "items_count": 1,
            "items": [item],
            "needs_shipping": True,
            "has_calculated_shipping": True,
            "totals": totals,
            "shipping_rates": [{"destination": address, "shipping_rates": [rate]}],
            "fees": [{"totals": MONEY | {"total_tax": "0", "total": str(fee)}}]
            if fee
            else [],
        }

    def reply(self, data, status=200):
        raw = c.compact(data)
        idx = len(self.traffic)
        self.starts.append(self.now)
        self.now += self.delays[idx]
        self.traffic.append([T + self.starts[-1], T + self.now, status, len(raw)])
        return raw, "synthetic"

    def __call__(self, path, token=None, payload=None):
        if path.startswith(c.API + "products"):
            p.require(not token and payload is None)
            return self.reply([self.product(i) for i in (12, 11, 10)])
        if path == p.sprint.CART:
            p.require(not token and not payload)
            return self.reply(self.body(True))
        p.require(token == "synthetic")
        if path == p.wire.UPDATE:
            p.require(payload["shipping_address"]["postcode"] == ADDRESS["postcode"])
            return self.reply(self.body())
        p.require(path == p.sprint.CART + "/add-item" and payload["quantity"] == 1)
        self.pick = payload["id"]
        return self.reply(self.body(), 201)

    def again(self, token):
        p.require(token == "synthetic" and self.pick)
        return self.reply(self.body())


def demo():
    report = {}
    for stage in ("start", "list", "address", "final"):
        shop = Shop()
        with (
            TemporaryDirectory() as d,
            patch.object(c, "millis", lambda shop=shop: T + shop.now),
            patch.object(h, "steady", lambda shop=shop: shop.now),
        ):
            home = Path(d).resolve() / "watch"
            shop.now = -6000
            h.begin(home, POLICY, stage)
            shop.now = 0

            def owner(msg, check, shop=shop):
                shop.now = max(shop.now, 3000)
                return True

            reply = h.tick(home, owner, lambda _, shop=shop: shop)
            report[stage] = {
                "state": reply["state"],
                "sku": [x["sku"] for x in reply["alerts"]],
                "ms": shop.now,
                "requests": len(shop.traffic),
                "restart": h.tick(home)["state"],
            }
    return {"offline": True, "ready_ms": 3000, "fee_waived_ms": 2500, "trials": report}
