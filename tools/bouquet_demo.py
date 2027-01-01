"""Exercise the same selection, local counters and decision code with no network."""

import tempfile
from pathlib import Path
from unittest.mock import patch

from tools import bouquet as b


def demo():
    base = 1900000000
    p = {
        "origin": b.c.LAB,
        "watch": [[i, "LEAD-" + chr(i + 55), 100000] for i in range(10, 13)],
        "shipping": 2500,
        "lead": 7,
        "times": [base + 6, base + 18],
        "until": base + 60,
    }
    rows = []
    for i, sku, _ in reversed(p["watch"]):
        m = {
            "product": i,
            "sku": sku,
            "unit": 97500,
            "instance": f"11223344-5566-4788-8999-0123456789{i}",
            "regular_at": base + (-10 if i == 10 else 3),
            "end": base + (12 if i == 11 else 30),
            "read": base + 6,
        }
        rows.append(
            {
                "id": i,
                "sku": sku,
                "prices": {
                    "price": "97500",
                    "sale_price": "97500",
                    "regular_price": "111000",
                    "currency_code": "KRW",
                    "currency_minor_unit": 0,
                },
                "on_sale": True,
                "extensions": {b.FIELD: m},
            }
        )

    class Public:
        def __init__(self, origin):
            self.traffic = []

        def __call__(self, path):
            raw = b.c.compact(rows)
            self.traffic.append([b.c.millis(), b.c.millis(), 200, len(raw)])
            return raw, None

    def guest(fetch, policy, active):
        active()
        b.require(policy["item"][1] == "LEAD-C")
        return [97500, 2500, 0, 100000], rows[0]["extensions"][b.FIELD]

    with (
        tempfile.TemporaryDirectory() as temp,
        patch.object(b.c, "millis", return_value=base * 1000) as clock,
        patch.object(b, "confirm", guest),
    ):
        home = Path(temp).resolve() / "trial"
        b.begin(home, p)
        clock.return_value += 6000
        result = b.tick(home, Public)
        return {
            "simulation": True,
            "sku": result["alerts"][0]["sku"],
            "total": result["alerts"][0]["total"],
            "lists": len(result["traffic"]),
            "carts": result["spent"],
            "on_restart": b.tick(home, Public)["state"],
        }
