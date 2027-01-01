"""Measure alternating product and private cart GETs during one precise store change."""

import json
import socket
import sys
import tempfile
import time
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_firstbasket_native_trial as lab

runtime, ROOT, need = lab.runtime, lab.ROOT, lab.need
PLAN = ROOT / "research/catch-renew-firstbasket-native-timing-plan.ko.md"
RUNNER = Path(__file__).with_name("catch_renew_firstbasket_native_timing_run.sh")
KINDS = ("threshold", "stock", "swap")
ORDERS = ("PCP", "CPC")
PRICES = lab.PRICES[:3]


def sources():
    files = [
        PLAN,
        RUNNER,
        Path(__file__),
        Path(lab.__file__),
        Path(lab.live.__file__),
        Path(lab.live.previous.__file__),
        lab.live.HERE / "catch_renew_firstinbox_store.php",
        Path(runtime.__file__),
        lab.live.HERE / "woo/bootstrap.php",
    ]
    return {
        str(p.resolve().relative_to(ROOT)): sha256(p.read_bytes()).hexdigest()
        for p in files
    }


def now():
    return time.time_ns() // 1000000


def study(ask, zone):
    def api(op, **opts):
        return ask("firstinbox", op=op, **opts)

    ids = api("seed", prices=PRICES)["ids"]

    def reset(kind):
        prices = PRICES if kind != "swap" else [36001, 36999, 37000]
        return api(
            "commit",
            prices=prices,
            stock=[kind != "stock", True, True],
            fee=5000,
            ttl=600,
        )

    def read(code, witness=False):
        start = now()
        if code == "P":
            trace = api("products", fields=lab.FIELDS)
            end = now()
            raw = trace.pop().encode()
            need(trace[3] == len(raw) and trace[2] == [200] and trace[4:] == [3, 1])
            rows = []
            for item in json.loads(raw):
                i = ids.index(item["id"])
                need(
                    item["sku"] == f"INBOX-{i}"
                    and item["type"] == "simple"
                    and item["on_sale"]
                )
                need(
                    item["prices"]["currency_code"] == "KRW"
                    and item["prices"]["currency_minor_unit"] == 0
                )
                need(item["is_purchasable"] and not item["is_on_backorder"])
                rows.append([i, int(item["prices"]["price"]), item["is_in_stock"]])
            trace = [*trace, rows]
        else:
            trace = api("basket", key=int(witness), slots=[], raw=True)
            end = now()
            raw = trace.pop().encode()
        return [code, start, end, lab.size(raw), trace]

    stamp = reset("first")
    setup = [api("basket", key=k, slots=[0, 1, 2]) for k in (0, 1)]
    records = []
    for order in ORDERS if zone == "UTC" else ORDERS[::-1]:
        groups = [("unchanged", 0)] + [(k, j) for k in KINDS for j in range(1, 4)]
        for kind, gap in groups if zone == "UTC" else groups[::-1]:
            event = {
                "kind": kind,
                "gap": gap,
                "order": order,
                "reset": reset("initial"),
                "reads": [],
            }
            for index, code in enumerate(order, 1):
                if gap == index:
                    time.sleep(max(0, int(time.time()) + 1.01 - time.time()))
                event["reads"].append(read(code))
                if gap == index:
                    start = now()
                    changes = (
                        api("rates", threshold=110001, fee=5000)
                        if kind == "threshold"
                        else reset(kind)
                    )
                    event["change"] = [start, now(), changes]
            event["decision"] = now()
            event["witness"] = [read("P", True), read("C", True)]
            records.append(event)
        print(zone, order, "done", file=sys.stderr, flush=True)
    return {
        "version": ask("versions"),
        "ids": ids,
        "initial": stamp,
        "setup": setup,
        "trials": records,
        "orders": api("end"),
    }


def measure(zone):
    need(socket.if_nameindex() == [(1, "lo")] and Path.cwd() == Path("/lab"))
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        lab.live.prepare(folder)
        with (
            patch.object(runtime, "HERE", folder),
            runtime.store(zone, bytecode=True) as ask,
        ):
            return study(ask, zone)


if __name__ == "__main__":
    pins = sources()
    stores = [measure(zone) for zone in ("UTC", "Asia/Seoul")]
    need(pins == sources())
    print(json.dumps({"sources": pins, "stores": stores}, separators=(",", ":")))
