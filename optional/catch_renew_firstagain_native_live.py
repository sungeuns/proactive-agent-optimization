"""Consume original Store API response bytes inside the namespace. Persist only the allowlist."""

import json
import socket
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_firstagain_cart as adapter

from . import catch_renew_firstagain_seller_live as lab
from . import catch_renew_firstagain_seller_repeat as edits

agent = adapter.agent
need = agent.need
SHOP = "trial"
SKU = "INBOX-0"


def ms():
    return time.time_ns() // 1000000


def encode(data):
    return json.dumps(data, separators=(",", ":")).encode()


def faults():
    return {
        "wrong_item": (("items", 0, "sku"), "OTHER"),
        "quantity": (("items", 0, "quantity"), True),
        "currency": (("totals", "currency_code"), "USD"),
        "minor": (("items", 0, "prices", "currency_minor_unit"), 1),
        "fee": (("totals", "total_fees"), "1"),
        "tax": (("totals", "total_tax"), "1"),
        "rate": (("shipping_rates", 0, "shipping_rates", 0, "selected"), False),
        "rate_cost": (("shipping_rates", 0, "shipping_rates", 0, "price"), "777"),
        "shipping": (("has_calculated_shipping",), False),
        "destination": (("shipping_rates", 0, "destination", "country"), "XX"),
        "line_total": (("items", 0, "totals", "line_total"), "1"),
        "total": (("totals", "total_price"), "99999"),
        "price": (("items", 0, "prices", "price"), "95001"),
        "stock": (("items", 0, "low_stock_remaining"), 0),
        "backorder": (("items", 0, "backorders_allowed"), True),
        "errors": (("errors",), ["hold"]),
        "history": (("extensions", agent.EXT, "rows", 0, 0), 0),
        "history_sku": (("extensions", agent.EXT, "sku"), "OTHER"),
        "history_price": (("extensions", agent.EXT, "rows", -1, 2), 98001),
        "history_expired": (("extensions", agent.EXT, "rows", -1, 4), 1),
        "history_extra": (("extensions", agent.EXT, "unexpected"), "hold"),
    }


def probe(raw, stamp, now, cart):
    failed = []
    for label, (path, value) in faults().items():
        d = json.loads(raw)
        part = d
        for k in path[:-1]:
            part = part[k]
        part[path[-1]] = value
        try:
            adapter.extract(encode(d), SHOP, SKU, stamp, now)
        except ValueError:
            failed.append(label)
        else:
            raise ValueError("Unsupported response accepted")
    for label, clock in (("future", stamp - 1), ("age", stamp + agent.MAX_AGE)):
        try:
            adapter.extract(raw, SHOP, SKU, stamp, clock)
        except ValueError:
            failed.append(label)
        else:
            raise ValueError("Unsupported time accepted")
    d = json.loads(raw)
    for field in ("shipping_address", "billing_address"):
        d[field].update(first_name="marker", address_1="marker", email="marker")
    d["items"][0]["name"] = "marker"
    d["extensions"]["other"] = {"secret": "marker"}
    d["unexpected"] = "marker"
    need(adapter.extract(encode(d), SHOP, SKU, stamp, now) == cart)
    return failed


def observe(ask):
    def call(op, **opts):
        return ask("firstinbox", op=op, **opts)

    result = {"versions": ask("versions"), "reads": [], "commits": []}
    until = call("seed", prices=[95000, 95000])["end"]
    watch = {"shop": SHOP, "sku": SKU, "enabled": True, "limit": 100000, "until": until}
    result["watch"] = watch
    previous = None

    def edit(price, fee):
        commits = call("joint", price=price, fee=fee, until=until, repeat=0)
        result["commits"].append(commits[0])

    def read(name, op="return", slot=0, valid=True):
        nonlocal previous
        # The raw body never leaves this local process or its PHP subprocess.
        response = call(op, slot=slot)
        stamp = ms()
        raw = response.pop().encode()
        need(response[3][-1] == (200 if op == "return" or slot == 10 else 201))
        rec = {
            "name": name,
            "codes": response[3],
            "totals": response[5],
            "checked": stamp,
            "bytes": len(raw),
        }
        result["reads"].append(rec)
        now = rec["reviewed"] = ms()
        if not valid:
            try:
                adapter.extract(raw, SHOP, SKU, stamp, now)
            except ValueError:
                rec["action"] = "hold"
                return
            raise ValueError("Unexpected native cart acceptance")
        cart = adapter.extract(raw, SHOP, SKU, stamp, now)
        need(cart["extensions"][agent.EXT] == response[6])
        rec["cart"] = cart
        rec["cartBytes"] = len(encode({"cart": cart}))
        choice = agent.evaluate(watch, previous, cart, now)
        rec["action"] = choice["action"]
        if name == "recovered":
            result["rejections"] = probe(raw, stamp, now, cart)
        if choice["action"] != "candidate":
            previous = cart["extensions"][agent.EXT]["rows"][-1]

    need(call("change", price=95000, fee=5000, minimum=110000) == [95000])
    read("unpublished", "prime", valid=False)
    edit(95000, 5000)
    read("enrolled")
    read("repeat")
    read("other", "fresh", slot=1, valid=False)
    read("coupon", "fresh", slot=10, valid=False)
    need(call("change", price=98000, fee=5000, minimum=110000) == [98000])
    read("intermediate", valid=False)
    edit(98000, 2000)
    read("continuous")
    edit(98000, 2001)
    edit(95000, 5000)
    read("recovered")
    need(call("change", price=95000, fee=5000, minimum=109000) == [95000])
    read("unsupported", valid=False)
    result["orders"] = call("end")[0]
    return result


def measure():
    if socket.if_nameindex() != [(1, "lo")] or Path.cwd() != Path("/lab"):
        raise RuntimeError("Use the native lab launcher")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)
        lab.prepare(path)
        bridge = path / "store.php"
        source = bridge.read_text()
        for old, new in [
            ("$op=$input['op'];", "$op=$input['op'];" + edits.ACTION),
            (
                "$bytes+=strlen($body);",
                "$bytes+=strlen($body); $GLOBALS['native_response']=$body;",
            ),
            (
                "$codes,$bytes,$out,$extension];",
                "$codes,$bytes,$out,$extension,$GLOBALS['native_response']];",
            ),
        ]:
            need(source.count(old) == 1)
            source = source.replace(old, new)
        bridge.write_text(source)
        with (
            patch.object(lab.runtime, "HERE", path),
            lab.runtime.store("UTC", bytecode=True) as ask,
        ):
            return observe(ask)


if __name__ == "__main__":
    print(json.dumps(measure(), indent=2))
