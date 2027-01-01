"""Run a joint WooCommerce seller and ten independent single-product controls."""

import json
import socket
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from .catch_renew_firstfleet_seller_cases import BAD, RETURN, ROUNDS, N, inputs, sources
from .catch_renew_firstfleet_seller_live import HERE, prepare, runtime


def controls(api, prices, fee):
    def fault(kind):
        return api("fault", slot=BAD, kind=kind)

    def confirm(ttl=900):
        return api("commit", prices=prices, fee=fee, ttl=ttl)

    data = {
        "coupon": api("prime", slot=10 + BAD),
        "cursor": api("return", slot=BAD, after="1"),
        "private": fault("private"),
        "price": fault("price"),
        "price_public": api("export"),
        "price_cart": api("fresh", slot=BAD),
        "fee": fault("fee"),
        "fee_public": api("export"),
        "fee_cart": api("fresh", slot=BAD),
        "reconfirm": confirm(),
        "profile": fault("profile"),
        "profile_cart": api("fresh", slot=BAD),
        "repaired": confirm(),
        "stock": fault("stock"),
        "stock_public": api("export"),
        "stock_cart": api("probe", slot=BAD, kind="stock"),
        "unaffected": api("return", slot=0),
        "restore": fault("restore"),
        "restocked": confirm(),
        "restocked_public": api("export"),
        "available": api("fresh", slot=BAD),
        "zone": api("probe", slot=3, kind="zone"),
        "mixed": api("probe", slot=4, kind="mixed"),
        "expired_commit": confirm(0),
        "short": confirm(2),
    }
    time.sleep(max(0, data["short"][0][-1] + 0.1 - time.time()))
    data["late"] = api("return", slot=0)
    data["late_public"] = api("export")
    return data


def series(ask, indices):
    def api(name, **kw):
        return ask("firstinbox", op=name, **kw)

    slots = range(len(indices))

    def carts(op):
        result = []
        for slot in slots:
            record = api(op, slot=slot, raw=True)
            body = record.pop()
            cart = json.loads(body)
            if (
                cart["items"][0]["sku"] != f"INBOX-{slot}"
                or cart["extensions"]["offerwatch-firstwindow"] != record[-1]
                or (op == "return" and len(body.encode()) != record[4])
            ):
                raise ValueError("Mismatched Store API body")
            result.append(record)
        return result

    data = {"version": ask("versions"), "indices": indices, "steps": []}
    for t in range(ROUNDS):
        values, fee = inputs(t)
        prices = [values[i] for i in indices]
        if t == 0:
            data["seed"] = api("seed", prices=prices)
            data["empty"] = api("export")
        point = {
            "commit": api("commit", prices=prices, fee=fee, ttl=900),
            "export": api("export"),
        }
        if t == 0:
            point["prime"] = carts("prime")
        if t == ROUNDS - 1 or (len(indices) == N and t in RETURN):
            point["return"] = carts("return")
        if t == ROUNDS - 1:
            point["fresh"] = carts("fresh")
        data["steps"].append(point)
    if len(indices) == N:
        data["controls"] = controls(api, prices, fee)
    data["orders"] = api("end")
    return data


def measure():
    if socket.if_nameindex() != [(1, "lo")] or Path.cwd() != Path("/lab"):
        raise RuntimeError("Use the seller lab launcher")
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        prepare(folder)
        store = folder / "store.php"
        source = store.read_text()
        marker = "$op=$input['op'];"
        fixture = (HERE / "catch_renew_firstfleet_seller_lab.php").read_text()
        if source.count(marker) != 1 or not fixture.startswith("<?php\n"):
            raise ValueError("Unexpected fixture")
        store.write_text(source.replace(marker, marker + fixture[5:]))
        with patch.object(runtime, "HERE", folder):
            with runtime.store("Asia/Seoul", bytecode=True) as ask:
                joint = series(ask, list(range(N)))
            separate = []
            for i in range(N):
                with runtime.store("Asia/Seoul", bytecode=True) as ask:
                    separate.append(series(ask, [i]))
    return {"joint": joint, "separate": separate}


if __name__ == "__main__":
    files = sources()
    result = measure()
    if files != sources():
        raise RuntimeError("Changed FirstFleet lab files")
    print(json.dumps({"sources": files, **result}, separators=(",", ":")))
