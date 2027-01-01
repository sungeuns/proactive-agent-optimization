"""Real expiry waits and fresh anonymous carts on the isolated Woo lab."""

import json
import os
import socket
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from itertools import product
from pathlib import Path

from . import catch_renew_clerk_live as lab
from . import catch_renew_rechecktime_woo_cases as design
from .catch_renew_shelfstart_woo_live import need

HERE = Path(__file__).resolve().parent


def clerk(home):
    source = (HERE / "catch_renew_shelfstart_woo.php").read_text()
    anchor = "if ($input['op']==='close')"
    step = (
        (HERE / "catch_renew_rechecktime_woo_lab.php").read_text().removeprefix("<?php")
    )
    edits = {
        anchor: step + "\n" + anchor,
        "['id'=>$id,'quantity'=>1]": "['id'=>$id,'quantity'=>$in['amount']]",
        "$item['quantity']===1": "$item['quantity']===$in['amount']",
    }
    for old, new in edits.items():
        need(source.count(old) == 1)
        source = source.replace(old, new)
    (home / "clerk.php").write_text(source)


def redact(delay, at):
    if delay is None:
        return None
    if delay == 0:
        return "now"
    due = delay + at / 1000
    label = min(design.DUE, key=lambda k: abs(due - design.DUE[k]))
    need(abs(due - design.DUE[label]) < 6)
    return label


def exercise(home, mode):
    repeat = mode == "repeat"
    zone = design.ZONES[int(repeat)]
    with lab.store(home) as (ask, _), ThreadPoolExecutor(max_workers=3) as pool:
        clerk(home)

        def call(op, **kwargs):
            return ask("clerk", op=op, **kwargs)

        call("setup")
        doc = {"versions": ask("versions"), "zone": zone, "samples": []}
        call(
            "change",
            prices={k: 96000 for k in design.SKUS},
            rates={"04524": 4000, "63122": 4000},
            out=None,
            reserve=None,
            extra="",
        )
        need(call("prepare", holds=design.HOLDS))
        start = time.monotonic_ns()

        def ms():
            return (time.monotonic_ns() - start) // 1_000_000

        def cart(pair):
            sku, q = pair
            begin = ms()
            receipt = call("cart", sku=sku, zone=zone, amount=q)
            end = ms()
            elapsed = receipt.pop("finished") - receipt.pop("started")
            return {
                "sku": sku,
                "requested": q,
                "begin": begin,
                "end": end,
                "cartMs": elapsed,
                "receipt": receipt,
            }

        doc["controls"] = call("controls")
        targets = {"initial": 0, "extend": 25000, "rebook": 43000}
        pairs = list(product(design.SKUS, design.QUANTITIES))[:: -1 if repeat else 1]
        for phase in design.PHASES:
            if phase != "initial":
                need(ms() < targets[phase])
                time.sleep((targets[phase] - ms()) / 1000)
            before = ms()
            if phase in ("extend", "rebook"):
                need(call(phase))
            probe = call("probe")
            observed = ms()
            delays = probe["estimate"]["rows"]
            if phase == "initial":
                targets.update(
                    first=observed + 1000 * (delays["OW-A"][0] + 2),
                    last=observed + 1000 * (delays["OW-A"][2] + 2),
                )
            if phase == "extend":
                targets["renewed"] = observed + 1000 * (delays["OW-E"][0] + 2)
            if phase == "rebook":
                targets["new"] = observed + 1000 * (delays["OW-G"][0] + 2)
            probe["estimate"]["rows"] = {
                k: [redact(t, observed) for t in row] for k, row in delays.items()
            }
            probe["earliest"]["rows"] = {
                k: redact(t, observed) for k, t in probe["earliest"]["rows"].items()
            }
            carts = list(pool.map(cart, pairs))
            doc["samples"].append(
                {
                    "phase": phase,
                    "before": before,
                    "observed": observed,
                    "probe": probe,
                    "carts": carts,
                    "end": ms(),
                }
            )
            print(
                mode,
                phase,
                before,
                observed,
                ms(),
                sum(c["receipt"]["status"] == 201 for c in carts),
                file=sys.stderr,
                flush=True,
            )
            if mode == "probe":
                break
        doc["cleanup"] = call("finish")
        doc["close"] = call("close")
        return doc


if __name__ == "__main__":
    need(
        socket.if_nameindex() == [(1, "lo")]
        and str(HERE) == "/lab/optional"
        and not Path("/home").exists()
        and sys.argv[1:] in (["first"], ["repeat"], ["probe"])
    )
    os.umask(0o077)
    with tempfile.TemporaryDirectory() as temp:
        print(json.dumps(exercise(Path(temp), sys.argv[1])))
