"""Time-controlled local demonstration using real Select response checks."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tools import handoff_demo as d
from tools import settle as s


class Shop(d.Shop):
    def __init__(self, mode, hint, edit):
        super().__init__(d.FREE, d.FIRST, edit, (100, 100, 70, 70, 70), end=32)
        self.mode, self.hint = mode, hint

    def product(self, i):
        data = super().product(i)
        if i == 10 and self.hint and self.mode != "plain":
            if self.mode == "html":
                data["price_html"] += (
                    f'<small class="ow-settle">포장비 변경까지 약 {self.hint}밀리초</small>'
                )
            else:
                data["extensions"][s.KEY] = {"wait_ms": self.hint}
        return data

    def panel(self):
        clear = self.now >= self.edit
        return super().panel() | {s.KEY: {"clear": clear}}


def trial(mode, hint=800, edit=750):
    shop = Shop(mode, hint, edit)
    with (
        TemporaryDirectory() as folder,
        patch.object(s.c, "millis", lambda: d.T + shop.now),
        patch.object(s.h, "steady", lambda: shop.now),
    ):
        home = Path(folder).resolve() / "watch"
        shop.now = -6000
        s.h.begin(home, d.POLICY, "address")
        shop.now = 0

        def sleep(seconds):
            shop.now += round(seconds * 1000)

        def owner(msg, check):
            shop.now = max(shop.now, 300)
            return True

        try:
            result = s.tick(
                home, mode, owner=owner, factory=lambda _: shop, sleep=sleep
            )
        except ValueError:
            result = {"state": "rejected", "alerts": []}
        return {
            "sku": [a["sku"] for a in result["alerts"]],
            "state": result["state"],
            "elapsed_ms": shop.now,
            "requests": len(shop.traffic),
            "restart": s.tick(home)["state"],
        }


def demo():
    return {
        "offline": True,
        "fee_change_ms": 750,
        "best_after": "LEAD-B",
        "announced": {m: trial(m) for m in s.MODES},
        "underestimated": {m: trial(m, 250) for m in s.MODES},
    }
