"""Fixed, opt-in synthetic fixture for an isolated agent host."""

import base64
import hmac
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from tools import nativewatch as n
from tools.agenda_demo import BASE, Local, offer, policy
from tools.lead_reader import require

START = BASE + 6
END = BASE + 18
KEY = b"local-fictional-merchant-test-data-only"


def utc(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")


def body():
    return {
        "id": 11,
        "sku": "LEAD-B",
        "status": "publish",
        "type": "simple",
        "catalog_visibility": "visible",
        "permalink": n.c.LAB + "/?product=example-lead-b",
        "purchasable": True,
        "stock_status": "instock",
        "backorders_allowed": False,
        "backordered": False,
        "date_modified_gmt": utc(START),
        "price": "97500",
        "regular_price": "111000",
        "sale_price": "97500",
        "on_sale": True,
        "date_on_sale_from_gmt": utc(START),
        "date_on_sale_to_gmt": utc(END),
    }


def packet():
    raw = n.c.compact(body())
    return n.receive(
        raw,
        signature=base64.b64encode(hmac.digest(KEY, raw, "sha256")).decode(),
        source=n.c.LAB + "/",
        topic="product.updated",
        key=KEY,
        origin=n.c.LAB,
        product=11,
        sku="LEAD-B",
        now=START * 1000,
    )


def fixture(home, step):
    now = {"begin": BASE, "notice": START, "tick": START + 1, "stop": START + 2}[
        step
    ] * 1000
    if step != "begin":
        with n.mem.exclusive(home):
            s = n.mem.current(home)
            if s.get("stopped") is True:
                return {
                    "state": "revoked",
                    "next": None,
                    "alerts": [],
                    "reads": 0,
                    "spent": 0,
                }
            require(s["native"]["fixture"] is True)
            now = max(now, s["clock"])

    def cart(fetch, p, active):
        active()
        return (
            [97500, 2500, 0, 100000],
            {
                "product": 11,
                "sku": "LEAD-B",
                "unit": 97500,
                "start": START,
                "end": END,
                "read": now // 1000,
            },
            now,
        )

    with patch.object(n.c, "millis", lambda: now), patch.object(n.a, "quote", cart):
        if step == "begin":
            n.begin(home, policy() | {"reads": 2, "cadence": 40}, fixture=True)
        if step == "notice":
            return n.notice(home, packet(), fixture=True)
        if step == "stop":
            n.a.stop(home)
            return {
                "state": "stopped",
                "alerts": [],
                "reads": 0,
                "spent": 0,
                "next": None,
            }

        def shop(_):
            return Local(offer(now // 1000, START, END) | {"extensions": []})

        return n.brief(n.tick(home, shop, fixture=True))


def demo():
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp).resolve() / "demo"
        return {
            "simulation": True,
            "steps": [
                {"step": step, **fixture(home, step)}
                for step in (
                    "begin",
                    "notice",
                    "notice",
                    "tick",
                    "tick",
                    "stop",
                    "tick",
                )
            ],
        }
