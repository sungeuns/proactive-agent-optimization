"""Synthetic local WooCommerce origin for a paired host and cart experiment."""

import json
import socket
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path

from . import catch_renew_clerk_live as prior

SCOPE = {"sku": "Mug", "zone": "63122", "currency": "KRW"}


def need(ok):
    if not ok:
        raise ValueError("unexpected chain lab state")


class Shop:
    def __init__(self, ask):
        self._ask = ask
        self.versions = ask("versions")
        need(ask("clerk", op="setup") == [1, 1, 0])
        self.set_price(96000, 4000)

    def set_price(self, unit, shipping, stock=True):
        need(type(unit) is int and 94000 <= unit <= 120000)
        need(type(shipping) is int and 0 <= shipping <= 10000 and type(stock) is bool)
        d = self._ask("clerk", op="change", state=[unit, shipping, 4000, not stock])
        need(d["counts"] == [1, 1, int(not stock)])
        return d["at"]

    def read(self):
        d = self._ask("clerk", op="read")
        return {**SCOPE, **d, "total": d["unit"] + d["shipping"]}

    def quote(self):
        d = self._ask("clerk", op="guest")
        status, *amounts = d["cart"]
        need(d["counts"] == [1, 1, int(status == 400)])
        if status == 400:
            need(not amounts)
            amounts = [0, 0, 0]
        else:
            need(status == 201 and sum(amounts[:2]) == amounts[2])
        unit, shipping, total = amounts
        return {
            **SCOPE,
            "quantity": 1,
            "available": status == 201,
            "status": status,
            "unit": unit,
            "shipping": shipping,
            "total": total,
            "at": d["finish"],
        }


@contextmanager
def setup():
    need(Path.cwd() == Path("/lab") and [n for _, n in socket.if_nameindex()] == ["lo"])
    with (
        tempfile.TemporaryDirectory(dir="/tmp") as tmp,
        prior.store(Path(tmp)) as (ask, _),
    ):
        clerk = Path(tmp) / "clerk.php"
        parts = clerk.read_text().split("ow_reply(match($input")
        need(len(parts) == 2 and "CL-101" in parts[0])
        need(parts[0].count("$price>=95000") == 1)
        code = (
            parts[0].replace("CL-101", "Mug").replace("$price>=95000", "$price>=94000")
        )
        clerk.write_text(
            code
            + Path(__file__)
            .with_name("catch_renew_chain_woo.php")
            .read_text()
            .removeprefix("<?php")
        )
        shop = Shop(ask)
        try:
            yield shop
        finally:
            need(ask("clerk", op="close") == [0, 0, 0])


def trial(smoke):
    rows = []
    cases = [
        ((96000, 4000, True), None),
        ((98000, 4000, True), None),
        ((96000, 4000, True), (96001, 4000, True)),
        ((96000, 4000, True), (96000, 4000, False)),
        ((96000, 4000, False), None),
        ((96000, 4000, True), None),
        ((96000, 5000, True), None),
        ((96000, 4000, True), (96000, 5000, True)),
        ((120000, 4000, True), None),
        ((95000, 4000, True), None),
    ]

    def now():
        return time.time_ns() // 1000000

    with setup() as shop:
        for start, edit in cases[:1] if smoke else cases:
            at = shop.set_price(*start)
            before = now()
            listing = shop.read()
            sent = now()
            changed = shop.set_price(*edit) if edit else None
            requested = now()
            cart = shop.quote()
            rows.append(
                {
                    "at": at,
                    "before": before,
                    "listing": listing,
                    "sent": sent,
                    "change": changed,
                    "requested": requested,
                    "cart": cart,
                    "returned": now(),
                }
            )
        batches = []
        if not smoke:
            with ThreadPoolExecutor(max_workers=8) as pool:
                for stock in (True, False, True):
                    at = shop.set_price(94000, 4000, stock)
                    listing = shop.read()
                    begin = now()
                    checks = [pool.submit(shop.quote) for _ in range(8)]
                    carts = [check.result() for check in checks]
                    batches.append(
                        {
                            "at": at,
                            "listing": listing,
                            "begin": begin,
                            "carts": carts,
                            "end": now(),
                        }
                    )
    return {"versions": shop.versions, "rows": rows, "batches": batches}


if __name__ == "__main__":
    need(sys.argv[1:] in (["--smoke"], ["--run"]))
    print(
        json.dumps(
            trial(sys.argv[1] == "--smoke"),
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
    )
