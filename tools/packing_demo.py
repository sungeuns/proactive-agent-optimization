"""Exercise the selector and persistent watch with invented times and merchant replies."""

import tempfile
from pathlib import Path
from unittest.mock import patch

from tools import packing as p


def demo():
    base = 1900000000
    policy = {
        "origin": p.c.LAB,
        "watch": [[i, "LEAD-" + chr(55 + i), 100000] for i in (10, 11, 12)],
        "shipping": 2500,
        "lead": 7,
        "times": [base + 6],
        "until": base + 60,
    }
    offers = [
        {
            "product": i,
            "sku": code,
            "unit": 97500,
            "regular_at": base + 3,
            "end": base + 24,
            "read": base + 6,
            "instance": f"11223344-5566-4788-8999-0123456789{i}",
        }
        for i, code, _ in policy["watch"]
    ]
    rows = [
        {
            "id": r["product"],
            "sku": r["sku"],
            "on_sale": True,
            "prices": {
                "currency_code": "KRW",
                "currency_minor_unit": 0,
                "price": "97500",
                "sale_price": "97500",
                "regular_price": "111000",
            },
            "extensions": {p.b.FIELD: r, p.FIELD: {"packing": 0}},
        }
        for r in offers
    ]
    changes = [r | {"packing": 2200 if r["product"] == 10 else 0} for r in offers]

    def reply(path):
        if path.startswith(p.c.API + "products"):
            return rows[::-1]
        address = {
            "country": "KR",
            "postcode": "" if path == p.sprint.CART else "04524",
        }
        return {
            "items": [],
            "coupons": [],
            "errors": [],
            "shipping_address": address,
            "billing_address": address,
            "extensions": {p.FIELD: {"offers": changes}},
        }

    class Fake:
        def __init__(self, origin):
            self.traffic = []

        def __call__(self, path, token=None, payload=None):
            if path.endswith("add-item"):
                p.require(payload == {"id": 11, "quantity": 1})
            raw = p.c.compact(reply(path))
            self.traffic.append(
                [
                    p.c.millis(),
                    p.c.millis(),
                    201 if path.endswith("add-item") else 200,
                    len(raw),
                ]
            )
            return raw, "trial"

    def again(fetch, key):
        return fetch(p.sprint.CART, key)

    with (
        tempfile.TemporaryDirectory() as root,
        patch.object(p.c, "millis", return_value=base * 1000) as clock,
        patch.object(p.sprint, "again", again),
        patch.object(p.sprint, "inspect_cart", return_value=[97500, 2500, 0, 100000]),
        patch.object(p.b, "receipt", return_value=offers[1]),
    ):
        folder = Path(root).resolve() / "trial"
        p.begin(folder, policy)
        clock.return_value += 6000
        res = p.tick(folder, Fake)
        (alert,) = res["alerts"]
        return {
            "simulation": True,
            "first_on_list": "LEAD-A",
            "packing_added": 2200,
            "sku": alert["sku"],
            "total": alert["total"],
            "carts": res["spent"],
            "http": len(res["traffic"]),
            "on_restart": p.tick(folder, Fake)["state"],
        }
