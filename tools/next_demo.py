"""Offline restart demonstration with a simulated checkout."""

import tempfile
from pathlib import Path
from unittest.mock import patch

from tools import next_sale as n

BASE = 1900000000


def grant(origin=n.c.LAB):
    return {
        "origin": origin,
        "item": [11, "LEAD-B", 100000],
        "until": BASE + 30 * 86400,
        "shipping": 2500,
        "budget": 3,
        "interval": 1,
    }


def event(number, regular, stamp):
    return {
        "origin": n.c.LAB,
        "offer": {
            "product": 11,
            "sku": "LEAD-B",
            "unit": 97500,
            "regular_at": regular,
            "read": stamp,
            "end": stamp + 60,
            "instance": f"00000000-0000-4000-8000-{number:012d}",
        },
    }


def demo():
    stamp = BASE

    class Local:
        traffic = ()

    with (
        tempfile.TemporaryDirectory() as tmp,
        patch.object(n.c, "millis", lambda: stamp * 1000),
        patch.object(n, "quote") as cart,
    ):
        folder = Path(tmp) / "watch"
        results = [n.begin(folder, grant())["state"]]
        stamp += 5
        results.append(n.hear(folder, event(1, BASE - 60, stamp), Local)["state"])
        stamp += 20 * 86400
        sale = event(2, stamp - 10, stamp)
        cart.return_value = [97500, 2500, 0, 100000], (stamp * 1000, sale["offer"])
        for _ in range(2):
            results.append(n.hear(folder, sale, lambda _: Local())["state"])
        void = {
            "origin": n.c.LAB,
            "product": 11,
            "cancel": sale["offer"]["instance"],
            "read": stamp,
        }
        results.append(n.hear(folder, void)["state"])
        results.append(n.stop(folder)["state"])
        return {
            "simulation": True,
            "after_days": 20,
            "steps": results,
            "cart_checks": cart.call_count,
        }
