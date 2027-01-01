"""Distinct-price follow-up on the frozen scratch cart protocol."""

from unittest.mock import patch

from . import lantern_cart_detach as detach

first = detach.first
h = detach.h
lab = first.lab
require = first.require
PLAN = "research/lantern-cart-transfer-plan.ko.md"
CHANGES = {
    3: "hold",
    4: "release",
    9: "spent",
    10: "available",
    14: "expire",
    15: "resume",
    20: "stock",
    21: "back",
}


def order(i, zone):
    return ("new", "one") if (i % 2 == 0) == (zone == "KR") else ("one", "new")


def run():
    rows = []
    with (
        patch.object(h, "quote_router", detach.router),
        h.local() as (ask, versions, client),
    ):
        cache = {z: detach.Detach(client, z) for z in lab.ZONES}
        for i in range(100):
            price = 104150 + i * 37 % 100
            if i and i % 10 == 0:
                first.stage(ask, client.pid, "swap" if i % 20 else "home")
            action = CHANGES.get(i % 25, "steady")
            first.stage(ask, client.pid, action)
            ask("update", id=client.pid, price=price)
            for zone in lab.ZONES[:: (-1 if i % 2 else 1)]:
                sequence = order(i, zone)
                runs = {k: first.read(client, cache, zone, k) for k in sequence}
                rows.append(
                    {
                        "step": i,
                        "zone": zone,
                        "price": price,
                        "event": action,
                        "first": sequence[0],
                        "runs": runs,
                    }
                )
            require(
                cache["KR"].tokens["Cart-Token"] != cache["JP"].tokens["Cart-Token"],
                "Guest overlap",
            )
            if i % 10 == 9:
                print(
                    i + 1,
                    "prices",
                    sum(
                        r["runs"]["new"]["total"] != r["runs"]["one"]["total"]
                        for r in rows
                    ),
                    "differences",
                    flush=True,
                )
        return {
            "versions": versions,
            "orders": ask("orders")["count"],
            "requests": client.count,
            "trials": rows,
        }
