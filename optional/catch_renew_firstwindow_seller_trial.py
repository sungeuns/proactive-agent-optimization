"""Local Store API field test, inside one bwrap namespace."""

import json
import socket
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from .catch_renew_firstwindow_seller import sources
from .catch_renew_firstwindow_seller_cases import FEES, FIRST_FEE, cases
from .catch_renew_firstwindow_seller_live import HERE, prepare, runtime


def series(ask):
    def op(name, **kw):
        return ask("firstinbox", op=name, **kw)

    data = {"version": ask("versions"), "seed": op("seed", prices=[95000, 95000])}
    data["change"] = op("change", price=95000, minimum=110000, fee=FIRST_FEE)
    data["unpublished"] = op("fresh", slot=0)
    data["invalid_expiry"] = op("confirm", slot=0, ttl=0, count=1)
    data["other_sku"] = op("confirm", slot=1, ttl=900, count=1)
    data["one"] = op("confirm", slot=0, ttl=900, count=1)
    data["prime"] = op("prime", slot=0)
    data["different"] = op("prime", slot=1)
    data["coupon"] = op("prime", slot=10)
    data["panels"] = {}
    for name, fees in FEES.items():
        panel = op("batch", fees=fees)
        panel["return"] = op("return", slot=0, after="1")
        if name == "descending":
            data["headers"] = op("headers", cases=[[w, t] for w, t, _ in cases()])
            data["other_return"] = op("return", slot=1, after="1")
            data["coupon_return"] = op("return", slot=10, after="1")
        data["panels"][name] = panel
    fee = fees[-1]
    data["edit"] = op("change", price=97000, minimum=110000, fee=fee)
    data["edited_cart"] = op("fresh", slot=0)
    data["profile"] = op("change", price=95000, minimum=109000, fee=fee)
    data["invalid_profile"] = op("confirm", slot=0, ttl=900, count=1)
    data["profile_cart"] = op("fresh", slot=0)
    data["end"] = op("end")
    return data


def edge(ask):
    def op(name, **kw):
        return ask("firstinbox", op=name, **kw)

    data = {"version": ask("versions"), "seed": op("seed", prices=[95000])}
    data["change"] = op("change", price=95000, minimum=110000, fee=5000)
    data["one"] = op("confirm", slot=0, ttl=900, count=1)
    data["prime"] = op("prime", slot=0)
    for i, (label, fee) in enumerate((("up", 5001), ("down", 5000)), start=1):
        data[label] = {
            "edit": op("edge", refresh=False, fee=fee),
            "old": op("return", slot=0, after=str(i)),
            "new": op("fresh", slot=0),
            "refresh": op("edge", refresh=True),
            "renewed": op("return", slot=0, after=str(i)),
            "independent": op("fresh", slot=0),
        }
    data["short"] = op("confirm", slot=0, ttl=2, count=1)
    time.sleep(max(0, data["short"][0] + 0.1 - time.time()))
    data["late"] = op("return", slot=0, after="2")
    data["end"] = op("end")
    return data


def measure():
    if socket.if_nameindex() != [(1, "lo")] or Path.cwd() != Path("/lab"):
        raise RuntimeError("Use the seller lab launcher")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)
        prepare(path)
        store = path / "store.php"
        source = store.read_text()
        marker = "$op=$input['op'];"
        fixture = (HERE / "catch_renew_firstwindow_seller_lab.php").read_text()
        if source.count(marker) != 1 or not fixture.startswith("<?php\n"):
            raise ValueError("Unexpected fixture")
        store.write_text(source.replace(marker, marker + fixture[5:]))
        with patch.object(runtime, "HERE", path):
            with runtime.store("Asia/Seoul", bytecode=True) as ask:
                data = {"lab": series(ask)}
            with runtime.store("UTC", bytecode=True) as ask:
                data["edge"] = edge(ask)
            return data


if __name__ == "__main__":
    files = sources()
    result = measure()
    if files != sources():
        raise RuntimeError("Changed FirstWindow lab files")
    print(json.dumps({"sources": files, **result}, separators=(",", ":")))
