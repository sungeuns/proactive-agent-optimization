"""Measure actual public responses for multiple checks of the same existing user cart."""

import gzip
import json
import socket
import tempfile
import time
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_firstbasket_cart as cart

from . import catch_renew_firstbasket_native_live as shop

basket, need, runtime = cart.basket, cart.need, shop.runtime
ROOT = runtime.ROOT
MODES = ("repeat", "item", "full", "common", "chosen")
PRICES = [11000] * 10
SIZES = (2, 4, 8, 10)


def now():
    return time.time_ns() // 1000000


def fingerprint():
    paths = [
        Path(__file__),
        Path(cart.__file__),
        Path(basket.__file__),
        Path(shop.__file__),
        Path(shop.previous.__file__),
        Path(runtime.__file__),
        Path(basket.feed.desk.__file__),
        Path(basket.feed.__file__),
        ROOT / "optional/catch_renew_firstinbox_store.php",
        ROOT / "optional/woo/bootstrap.php",
        ROOT / "optional/catch_renew_firstbasket_cost_run.sh",
        ROOT / "research/catch-renew-firstbasket-plan.ko.md",
    ]
    return {str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest() for p in paths}


def sizes(raw):
    return [len(raw), len(gzip.compress(raw, compresslevel=6, mtime=0))]


def study(zone, ask):
    def api(op, **args):
        return ask("firstinbox", op=op, **args)

    ids = api("seed", prices=PRICES)["ids"]
    stamp = api("commit", prices=PRICES, stock=[True] * 10, fee=5000, ttl=600)
    data = {
        "ids": ids,
        "zone": zone,
        "stamp": stamp,
        "version": ask("versions"),
        "runs": [],
    }
    for n in SIZES:
        slots = list(range(n))
        names = ["INBOX-" + str(i) for i in slots]
        expected = {name: (ids[i], PRICES[i]) for i, name in enumerate(names)}
        quote = basket.terms(names, expected, 5000, 110000)
        started = api("basket", key=n, slots=slots, raw=True)
        need(cart.verify(started.pop().encode(), quote, 200000) == quote["total"])
        record = {"n": n, "start": started, "modes": []}
        data["runs"].append(record)
        for mode in MODES if zone == "UTC" else MODES[::-1]:
            result = {"mode": mode, "begin": now(), "reads": []}
            for i in slots if mode in ("repeat", "item") else [None]:
                group = (
                    ids[:n] if mode == "chosen" else [ids[i]] if mode == "item" else []
                )
                fields = mode not in ("repeat", "full")
                opts = {}
                if group:
                    opts["include"] = group
                if fields:
                    opts["fields"] = cart.FIELDS
                trace = api("products", **opts)
                raw = trace.pop().encode()
                cart.products(
                    raw, expected if i is None else {names[i]: expected[names[i]]}
                )
                snapshot = basket.feed.desk.reduce_items(basket.feed.desk.native(raw))
                result["reads"].append(
                    [trace, sizes(raw), len(cart.path(group, fields)), snapshot]
                )
            events = api("basket", key=n, slots=[], raw=True)
            raw = events.pop().encode()
            total = cart.verify(raw, quote, 200000)
            result.update(end=now(), cart=events, bytes=sizes(raw), total=total)
            record["modes"].append(result)
    data["orders"] = api("end")[0]
    return data


def measure(zone):
    need(socket.if_nameindex() == [(1, "lo")] and Path.cwd() == Path("/lab"))
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        shop.prepare(folder)
        with (
            patch.object(runtime, "HERE", folder),
            runtime.store(zone, bytecode=True) as ask,
        ):
            return study(zone, ask)


if __name__ == "__main__":
    print(
        json.dumps(
            {
                "sources": fingerprint(),
                "stores": [measure(zone) for zone in ("UTC", "Asia/Seoul")],
            },
            indent=2,
        )
    )
