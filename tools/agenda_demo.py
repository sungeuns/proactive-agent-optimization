"""Offline watch with a change of plan. One of two public rechecks is reserved."""

import tempfile
from pathlib import Path
from unittest.mock import patch

from tools import agenda as a

BASE = 1900000000


def policy():
    return {
        "origin": a.c.LAB,
        "item": [11, "LEAD-B", 100000],
        "shipping": 2500,
        "budget": 1,
        "reads": 3,
        "interval": 1,
        "cadence": 3600,
        "until": BASE + 86400,
    }


def offer(stamp, start, end, *, unit=97500):
    live = start <= stamp < end
    prices = {
        "price": str(unit if live else 111000),
        "currency_code": "KRW",
        "currency_minor_unit": 0,
        "sale_price": str(unit if live else 111000),
        "regular_price": "111000",
    }
    return {
        "id": 11,
        "sku": "LEAD-B",
        "prices": prices,
        "on_sale": live,
        "extensions": {a.FIELD: {"check_at": start} if stamp < start else []},
    }


class Local:
    def __init__(self, data):
        self.data = data
        self.traffic = []

    def __call__(self, path):
        return a.c.compact(self.data), None


def demo():
    now = BASE
    original = BASE + 600
    revised = BASE + 3 * 3600

    def cart(fetch, p, active):
        active()
        return (
            [97500, 2500, 0, 100000],
            {
                "read": now,
                "start": revised,
                "end": revised + 300,
                "product": 11,
                "sku": "LEAD-B",
                "unit": 97500,
            },
            now * 1000,
        )

    out = []
    with (
        tempfile.TemporaryDirectory() as tmp,
        patch.object(a.c, "millis", lambda: now * 1000),
        patch.object(a, "quote", cart),
    ):
        home = Path(tmp) / "watch"
        a.begin(home, policy())
        for now in (BASE, original - 1, original + 1, revised + 1, revised + 2):
            page = offer(now, original if now == BASE else revised, revised + 300)
            r = a.tick(home, lambda _, page=page: Local(page))
            out.append(
                {
                    "elapsed": now - BASE,
                    "state": r["state"],
                    "public": r["reads"],
                    "carts": r["spent"],
                }
            )
        a.stop(home)
    return {"simulation": True, "timeline": out}
