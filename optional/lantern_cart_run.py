"""Synthetic saved-cart trials. No live customers or remote operations."""

import time
from unittest.mock import patch

from tools.lantern_cart import Watch, candidate, confirm, delivered

from . import lantern_panel as screen
from .lantern_cart_http import UCP, lab, local, require

MODES = (*UCP, "filter", "fresh")
EVENTS = (
    "steady",
    "hold",
    "release",
    "swap",
    "spent",
    "available",
    "rise",
    "reset",
    "expire",
    "resume",
    "stock",
    "back",
    "minimum",
    "restore",
    "home",
)
TARGET = 94200
SKU = "UTC"
WARNINGS = {
    "out_of_stock",
    "discount_code_invalid",
    "discount_code_user_not_logged_in",
    "discount_code_expired",
    "discount_code_user_ineligible",
}


def stage(ask, pid, event):
    if event in ("swap", "home"):
        for zone in lab.ZONES:
            ask(
                "zones",
                op="set",
                country=zone,
                before_coupon=(zone == "KR") == (event == "home"),
            )
    elif event in ("rise", "reset"):
        ask("update", id=pid, price=104200 + int(event == "rise"))
    elif event in ("stock", "back"):
        ask("update", id=pid, stock=event == "back")
    elif event != "steady":
        ask("versions", stage=event)


def policy(pid, zone):
    addr = lab.address(zone)
    # The coupon can expire inside this longer, user-approved watch window.
    now = int(time.time())
    return Watch(
        pid,
        SKU,
        "save10",
        zone,
        addr["state"],
        addr["postcode"],
        TARGET,
        now - 1,
        now + 60,
    )


def describe(data, cost, w):
    messages = [m["code"] for m in data.get("messages", [])]
    require(set(messages) <= WARNINGS, "Unclassified warning")
    discounts = data.get("discounts", {})
    applied = discounts.get("applied", [])
    totals = {t["type"]: t["amount"] for t in data.get("totals", [])}
    # Deliberately ignore the retry header for the replay negative control.
    raw = candidate(w, data, replayed=False)
    return {
        "status": data["ucp"]["status"],
        "warnings": messages,
        "echo": discounts.get("codes") == [w.coupon],
        "applied": sum(a["amount"] for a in applied if a["code"] == w.coupon),
        "subtotal": totals.get("subtotal"),
        "shipping": totals.get("fulfillment"),
        "total": totals.get("total"),
        "proceed": candidate(w, data, replayed=cost["replayed"]),
        "display": raw and totals["total"] <= w.ceiling,
        "meter": cost,
    }


def region(ask, c, zone, offers, show):
    w = policy(c.pid, zone)
    expected = ask("rest", id=c.pid, coupon="save10", **lab.address(zone))
    truth = {k: expected[k] for k in ("status", "discount", "shipping", "total")}
    received = []

    def read():
        cart, status, cost = c.fresh(zone)
        received.append((cart, status, cost))
        return cart

    total = confirm(
        w, clock=lambda: int(time.time()), permitted=lambda: True, fresh=read
    )
    ((cart, status, cost),) = received
    quote = delivered(w, cart) if cart else None
    notifications = {k: v["display"] for k, v in offers.items()}
    notifications["fresh"] = total is not None
    notifications["filter"] = offers["put"]["proceed"] and total is not None
    require(
        total in (None, TARGET)
        and all(v["total"] == TARGET for v in offers.values() if v["display"]),
        "Unexpected displayed price",
    )
    visible = show({k: [SKU, TARGET] for k, v in notifications.items() if v})
    require(int(time.time()) < w.end, "Trial window ended")
    return {
        "reference": truth,
        "status": status,
        "quote": quote,
        "accepted": total,
        "meters": cost,
        "visible": visible,
    }


def run():
    stores = []
    templates = {
        "lantern_" + tag: (
            "OfferWatch   /   UTC",
            f"쿠폰 적용 및 배송비 포함 {price:,}원",
        )
        for tag, price in (("exact", TARGET), ("wrong", TARGET + 1))
    }
    with (
        patch.multiple(screen, PRODUCT=SKU, TEMPLATES=templates),
        screen.panels(MODES) as show,
    ):
        for repeat in range(2):
            with local() as (ask, versions, client):
                warm = {}
                for mode in UCP[:3]:
                    data, cost = client.native(mode)
                    require(
                        candidate(
                            policy(client.pid, "KR"), data, replayed=cost["replayed"]
                        ),
                        "Initial applied coupon",
                    )
                    warm[mode] = cost
                rows = []
                for i, event in enumerate(EVENTS):
                    stage(ask, client.pid, event)
                    order = UCP[i % 4 :] + UCP[: i % 4]
                    offers = {}
                    for mode in order[::-1] if repeat else order:
                        data, cost = client.native(mode)
                        offers[mode] = describe(data, cost, policy(client.pid, "KR"))
                    zones = {
                        z: region(ask, client, z, offers, show)
                        for z in lab.ZONES[:: (-1 if repeat else 1)]
                    }
                    rows.append({"event": event, "offers": offers, "zones": zones})
                    print(
                        repeat,
                        event,
                        [k for k, v in offers.items() if v["display"]],
                        [v["quote"] for v in zones.values()],
                        flush=True,
                    )
                stores.append(
                    {
                        "versions": versions,
                        "warm": warm,
                        "rows": rows,
                        "requests": client.count,
                        "orders": ask("orders")["count"],
                    }
                )
    return stores
