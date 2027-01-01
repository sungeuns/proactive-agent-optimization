"""Use fresh stores with either the old publisher or the new one."""

import json
import socket
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from .catch_renew_firststock_seller_cases import (
    LAB,
    RETURNS,
    ROUNDS,
    fleet,
    inputs,
    lab,
    sources,
)


def cart(api, op, slot, **kwargs):
    trace = api(op, slot=slot, raw=True, **kwargs)
    body = trace.pop()
    reply = json.loads(body)
    if (
        reply["items"][0]["sku"] != f"INBOX-{slot % 10}"
        or reply["extensions"]["offerwatch-firstwindow"] != trace[-1]
        or (op == "return" and len(body.encode()) != trace[4])
    ):
        raise ValueError("Store API mismatch")
    return trace


def campaign(ask):
    def api(op, **kwargs):
        return ask("firstinbox", op=op, **kwargs)

    def carts(op):
        return [cart(api, op, i) for i in range(10)]

    api("seed", prices=inputs(1)["prices"])
    data = {"versions": ask("versions"), "empty": api("export"), "steps": []}
    for t in range(1, ROUNDS + 1):
        step = {
            "commit": api("commit", **inputs(t)),
            "export": api("export"),
            "products": api("products"),
        }
        if t == 1:
            step["prime"] = carts("prime")
        if t in RETURNS:
            step["return"] = carts("return")
        if t == ROUNDS:
            step["fresh"] = carts("fresh")
        data["steps"].append(step)
    data["next"] = api("commit", **inputs(ROUNDS))
    data["after"] = api("export")
    data["orders"] = api("end")
    return data


def controls(ask):
    def api(op, **kwargs):
        return ask("firstinbox", op=op, **kwargs)

    def commit(states, ttl=900):
        return api("commit", prices=prices, fee=5000, stock=states, ttl=ttl)

    def snapshot():
        return {
            "export": api("export"),
            "carts": [cart(api, "return", i) for i in range(3)],
        }

    prices = [95000] * 3
    initial = [True] * 3
    api("seed", prices=prices)
    data = {
        "versions": ask("versions"),
        "start": commit(initial),
        "prime": [cart(api, "prime", i) for i in range(3)],
    }
    data["withheld"] = commit([None, False, True])
    data["masked"] = snapshot()
    data["products"] = api("products")
    data["restored"] = commit(initial)
    data["ready"] = snapshot()
    data["after"] = cart(api, "return", 2, after="1")
    data["coupon"] = cart(api, "prime", 12)
    for kind in ("price", "stock", "profile"):
        api("alter", kind=kind)
        data[kind] = snapshot()
        data[kind]["restore"] = commit(initial)
    data["zero"] = commit(initial, 0)
    data["short"] = commit(initial, 3)
    time.sleep(max(0, data["short"][0][-1] + 0.05 - time.time()))
    data["late"] = snapshot()
    data["orders"] = api("end")
    return data


def setup(folder):
    lab.prepare(folder)
    marker = "$op=$input['op'];"
    fixture = LAB.read_text()
    store = folder / "store.php"
    source = store.read_text()
    if source.count(marker) != 1 or not fixture.startswith("<?php\n"):
        raise ValueError("Incorrect fixture")
    store.write_text(source.replace(marker, marker + fixture[5:]))


def baseline(folder):
    # Exactly the same native edits as the treatment. Only the tested publisher changes.
    (folder / "stock.php").write_bytes(fleet.PLUGIN.read_bytes())
    boot = folder / "bootstrap.php"
    boot.write_text(
        boot.read_text().replace(
            "define('OW_FIRSTSTOCK_LAB',true);", "define('OW_FIRSTFLEET_LAB',true);"
        )
    )
    store = folder / "store.php"
    source = store.read_text()
    publish = (
        "ow_firststock_publish(time()+$ttl,array_map(static fn($s)=>$s===null,$stock))"
    )
    if source.count(publish) != 1:
        raise ValueError("Unexpected publication")
    store.write_text(
        source.replace(publish, "ow_firstfleet_publish(time()+$ttl)").replace(
            "ow_firststock_export()", "ow_firstfleet_export()"
        )
    )


def measure():
    if socket.if_nameindex() != [(1, "lo")] or Path.cwd() != Path("/lab"):
        raise RuntimeError("Run from the namespace launcher")
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        setup(folder)
        with patch.object(lab.runtime, "HERE", folder):
            with ThreadPoolExecutor(max_workers=1) as pool:

                def extra():
                    with lab.runtime.store("UTC", bytecode=True) as ask:
                        return controls(ask)

                checks = pool.submit(extra)
                with lab.runtime.store("Asia/Seoul", bytecode=True) as ask:
                    treatment = campaign(ask)
                checks = checks.result()
            baseline(folder)
            with lab.runtime.store("Asia/Seoul", bytecode=True) as ask:
                previous = campaign(ask)
    return {"treatment": treatment, "previous": previous, "controls": checks}


if __name__ == "__main__":
    pins = sources()
    data = measure()
    if sources() != pins:
        raise RuntimeError("Source drift")
    print(json.dumps({"sources": pins, **data}, separators=(",", ":")))
