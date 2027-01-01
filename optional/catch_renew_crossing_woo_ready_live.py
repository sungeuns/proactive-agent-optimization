"""Paired empty guest cart control on the private crossing lab."""

import json
import os
import socket
import sys
import tempfile
from itertools import product
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_crossing_woo_live as lab
from .catch_renew_crossing_woo_live import clock, need, runtime, shop

METHODS = ("ready", "addressed", "one")
LAG = 100


def address(zone):
    addr = {"country": "KR", "state": "", "postcode": zone}
    return {"shipping_address": addr, "billing_address": addr}


def empty(code, doc, zone=None):
    need(code == 200 and doc["items"] == [] and not doc["coupons"])
    if zone is not None:
        need(doc["shipping_address"]["postcode"] == zone)


def step(ctx, headers, arm, zone, sku, prepare):
    _, meta, port, key, _ = ctx
    pid = meta["ids"][sku]
    trace = []

    def call(route, body=None):
        return lab.request(port, key, headers, trace, LAG, route, body)

    t = clock()
    if prepare:
        empty(*call("cart"))
        if arm == "addressed":
            empty(*call(lab.WRITES[0], address(zone)), zone)
        return {"zone": zone, "sku": sku, "arm": arm, "trace": trace, "ns": clock() - t}
    item = {"id": pid, "quantity": 1}
    if arm == "ready":
        parts = [
            {
                "method": "POST",
                "path": lab.PREFIX + route,
                "headers": {"Nonce": headers["Nonce"]},
                "body": body,
            }
            for route, body in zip(lab.WRITES, (address(zone), item), strict=True)
        ]
        status, doc = call("batch", {"requests": parts, "validation": "normal"})
        need(status == 207)
        first, last = doc["responses"]
        empty(first["status"], first["body"], zone)
        code, cart = last["status"], last["body"]
    else:
        code, cart = call(lab.WRITES[1], item)
    bill = lab.decode(code, cart, sku, zone, pid)
    return {"arm": arm, "trace": trace, "ns": clock() - t, "bill": bill}


def study(root):
    with lab.service(root) as ctx:
        ask, meta, _, _, log = ctx
        target = meta["public"]
        for arm in ("serial", "batch", "one"):
            lab.run_one(ctx, arm, "OW-A", "04524", 0)
        warm = len(log.read_text().splitlines())
        need(warm == 6)
        meta["reset"] = ask(
            "shelf",
            op="change",
            prices=dict.fromkeys(shop.SKUS, 97000),
            rates=dict.fromkeys(shop.ZONES, 4000),
            reserve=None,
            out=None,
            extra="",
        )
        meta["initial"] = ask("shelf", op="public")
        cases = list(product(shop.ZONES, shop.SKUS))
        carts = {}
        openings = []
        for i, (z, k) in enumerate(cases):
            for arm in METHODS[:2][:: -1 if i % 2 else 1]:
                h = {}
                openings.append(step(ctx, h, arm, z, k, True))
                carts[z, k, arm] = h
        meta["openings"] = openings
        meta["distinct"] = len({h["Cart-Token"] for h in carts.values()})
        need(meta["distinct"] == len(carts))
        print(
            "opened", len(carts), "independent empty carts", file=sys.stderr, flush=True
        )
        meta["change"] = ask(
            "shelf",
            op="change",
            prices=dict(zip(shop.SKUS, lab.PRICES, strict=True)),
            rates=target["rates"],
            reserve="OW-C",
            out="OW-H",
            extra="OW-F",
        )
        meta["public"] = ask("shelf", op="public")
        meta["cases"] = []
        for i, (z, k) in enumerate(cases):
            j = i % 3
            rows = []
            for arm in METHODS[j:] + METHODS[:j]:
                rows.append(
                    lab.run_one(ctx, arm, k, z, LAG)
                    if arm == "one"
                    else step(ctx, carts.pop((z, k, arm)), arm, z, k, False)
                )
            meta["cases"].append({"zone": z, "sku": k, "rows": rows})
        meta["metrics"] = [json.loads(s) for s in log.read_text().splitlines()[warm:]]
        need(not carts and len(meta["metrics"]) == 96)
    return meta


def main():
    need(
        sys.argv[1:] == ["--run"]
        and socket.if_nameindex() == [(1, "lo")]
        and lab.HERE == Path("/lab/optional")
    )
    os.umask(0o077)
    root = runtime.HERE
    src = (root / "bootstrap.php").read_text()
    tag = "if ($role==='store_return')"
    need(src.count(tag) == 1)
    with tempfile.TemporaryDirectory() as tmp, patch.object(runtime, "HERE", Path(tmp)):
        (runtime.HERE / "bootstrap.php").write_text(src.replace(tag, shop.HOOK + tag))
        (runtime.HERE / "shelf.php").write_bytes(lab.SHELF.read_bytes())
        (runtime.HERE / "patch.php").write_bytes((root / "patch.php").read_bytes())
        result = study(root)
    print(json.dumps(result, separators=(",", ":")))


if __name__ == "__main__":
    main()
