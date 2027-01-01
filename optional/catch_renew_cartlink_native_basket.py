"""Preserve per-line associations in a real two-item cart without exposing guest keys."""

import json
import socket
import time
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_cartlink_native_live as lab

PLAN = lab.ROOT / "research/catch-renew-cartlink-native-basket-plan.ko.md"
PHP = Path(__file__).with_suffix(".php")
RUN = PHP.with_suffix(".sh")
ORIGINAL = lab.clean
need = lab.need


def pins():
    return lab.pins() | {
        str(p.relative_to(lab.ROOT)): sha256(p.read_bytes()).hexdigest()
        for p in (PLAN, PHP, RUN, Path(__file__))
    }


def scrub(cart):
    d = ORIGINAL(cart)
    mapping = {
        item["key"]: "1" * 32 if item["sku"] == "CL-01" else "2" * 32
        for item in cart["items"]
    }
    for src, dst in zip(cart["items"], d["items"], strict=True):
        dst["key"] = mapping[src["key"]]
    for pack, public in zip(cart["shipping_rates"], d["shipping_rates"], strict=True):
        for src, dst in zip(pack["items"], public["items"], strict=True):
            dst["key"] = mapping[src["key"]]
    return d


def read(run, pid, methods, port, key):
    def action(k, **kw):
        return run("cartlink", action=k, id=pid, **kw)

    def second(amount=10000, status="publish"):
        return action("basket", amount=amount, status=status)[0]

    t = int(time.time())

    def first(sale):
        return action(
            "terms",
            start=t - 60,
            end=t + 600,
            sale=sale,
            stock=7,
            status="publish",
            shipping=5000,
            threshold=200000,
            virtual=False,
            vat=False,
            backorders=False,
        )

    def get(name):
        before = action("observe")
        res = c.call()
        cases[name] = {"before": before, "after": action("session"), **res}

    cases = {}
    first(None)
    other = second()
    c = lab.Client(port, key)
    need(not c.call()["cart"]["items"])
    addr = {"country": "KR", "postcode": "04524", "city": "", "state": ""}
    c.call("/update-customer", {"shipping_address": addr, "billing_address": addr})
    for ident in (pid, other):
        c.call("/add-item", {"id": ident, "quantity": 1})
    need(action("pin") == [2, 2, 0, 135000])
    get("regular")
    first(95000)
    get("sale")
    need(second(10001) == other)
    get("otherChanged")
    need(second(10001, "draft") == other)
    get("otherGone")
    need(second(10001) == other)
    get("otherRestored")
    return {
        "versions": run("versions"),
        "start": t - 60,
        "end": t + 600,
        "ids": [pid, other],
        "calls": c.calls,
        "cases": cases,
    }


def measure():
    need(Path.cwd() == Path("/lab") and socket.if_nameindex() == [(1, "lo")])
    sources = pins()
    with lab.shop(plugin=PHP.read_bytes()) as args, patch.object(lab, "clean", scrub):
        result = read(*args)
    need(pins() == sources)
    return {"inputs": sources, "packages": lab.runtime.PACKAGES, **result}


if __name__ == "__main__":
    print(json.dumps(measure(), ensure_ascii=False, indent=2))
