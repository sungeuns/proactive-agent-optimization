"""Compare real native catalog pages under seller edits in two disposable stores."""

import json
import socket
import sys
import tempfile
import time
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_firstdesk_seller_live as live

runtime = live.runtime
ROOT = runtime.ROOT
PLAN = ROOT / "research/catch-renew-firstdesk-seller-plan.ko.md"
RUNNER = Path(__file__).with_name("catch_renew_firstdesk_seller_run.sh")
SIZES = (3, 5, 6, 100)
PATTERNS = ("stock", "price")
TRANSITIONS = (
    ("stock", 8, 3, 5, 1),
    ("stock", 3, 8, 5, 1),
    ("price", 5, 8, 3, 2),
    ("price", 0, 7, 3, 1),
)
CONTROLS = (
    ("initial", 5000, 120),
    ("fee", 5001, 180),
    ("restored", 5000, 90),
    ("held", 5000, 240),
    ("short", 5000, 5),
)


def need(value):
    if not value:
        raise ValueError("Unrecognized native result")


def sources():
    paths = [
        PLAN,
        RUNNER,
        Path(__file__),
        Path(live.__file__),
        Path(runtime.__file__),
        runtime.HERE / "bootstrap.php",
        live.HERE / "catch_renew_firstinbox_store.php",
    ]
    return {
        str(path.resolve().relative_to(ROOT)): sha256(path.read_bytes()).hexdigest()
        for path in paths
    }


def prepare(folder):
    live.prepare(folder)
    store = folder / "store.php"
    marker = "$op=$input['op'];"
    cleanup = """
if ($op==='cleanup') {
    wc_scheduled_sales();
    ow_reply([time()]);
}
"""
    text = store.read_text()
    need(text.count(marker) == 1)
    store.write_text(text.replace(marker, marker + cleanup))


def native(api, ids, width=100, page=1):
    row = api("products", per_page=width, page=page)
    raw = row.pop().encode()
    need(len(raw) == row[3])
    items = json.loads(raw)
    need(type(items) is list)
    kept = []
    for item in items:
        slot = ids.index(item["id"])
        prices = item["prices"]
        need(item["sku"] == "INBOX-" + str(slot) and item["type"] == "simple")
        need(prices["currency_code"] == "KRW" and prices["currency_minor_unit"] == 0)
        need(not item["extensions"] and item["is_on_backorder"] is False)
        need(
            not any(
                k in item or k in prices
                for k in (
                    "shipping",
                    "shipping_cost",
                    "date_on_sale_to",
                    "date_on_sale_to_gmt",
                    "sale_end",
                    "sale_end_date",
                )
            )
        )
        kept.append([slot, int(prices["price"]), item["is_in_stock"], item["on_sale"]])
    return [*row, sha256(raw).hexdigest(), kept]


def observation(api, ids):
    runs = {}
    for name, fee, ttl in CONTROLS:
        active = [name != "held", *([True] * 9)]
        published = api("commit", prices=[95000] * 10, stock=active, fee=fee, ttl=ttl)
        report = {
            "commit": published,
            "page": native(api, ids),
            "cart": api("prime" if name == "initial" else "return", slot=0),
        }
        if name == "held":
            need(api("hide", value=True) == ["yes"])
            report["hidden"] = native(api, ids)
            need(api("hide", value=False) == ["no"])
        else:
            report["fresh"] = api("fresh", slot=0)
        runs[name] = report
    need(time.time() < published["until"])
    time.sleep(max(0, published["until"] + 1.1 - time.time()))
    for label in ("late", "settled"):
        if label == "settled":
            runs["cleanup"] = api("cleanup")[0]
        runs[label] = {
            "page": native(api, ids),
            "cart": api("return", slot=0),
            "fresh": api("fresh", slot=0),
        }
    return runs


def rotate(api, name, slot):
    prices = [95000 + int(name == "price" and slot == i) for i in range(10)]
    stock = [not (name == "stock" and slot == i) for i in range(10)]
    return api("commit", prices=prices, stock=stock, fee=5000, ttl=300)


def study(ask, zone):
    def api(op, **opts):
        return ask("firstinbox", op=op, **opts)

    ids = api("seed", prices=[95000] * 10)["ids"]
    need(len(set(ids)) == 10 and ids == sorted(ids))
    result = {
        "version": ask("versions"),
        "controls": observation(api, ids),
        "patterns": {},
        "flips": [],
    }
    for name in PATTERNS:
        need(api("hide", value=name == "stock") == ["yes" if name == "stock" else "no"])
        records = []
        for j in range(10):
            i = j if zone == "UTC" else 9 - j
            rec = {"slot": i, "commit": rotate(api, name, i), "pages": {}}
            for width in SIZES if zone == "UTC" else SIZES[::-1]:
                size = 9 if name == "stock" else 10
                rec["pages"][str(width)] = [
                    native(api, ids, width, p)
                    for p in range(1, 1 + (size + width - 1) // width)
                ]
            records.append(rec)
        result["patterns"][name] = records
        print(zone, name, "completed", file=sys.stderr, flush=True)
    for name, a, b, width, cut in TRANSITIONS:
        api("hide", value=name == "stock")
        size = 9 if name == "stock" else 10
        first = rotate(api, name, a)
        head = [native(api, ids, width, p) for p in range(1, cut + 1)]
        second = rotate(api, name, b)
        tail = [
            native(api, ids, width, p)
            for p in range(cut + 1, 1 + (size + width - 1) // width)
        ]
        result["flips"].append(
            {
                "first": first,
                "head": head,
                "second": second,
                "tail": tail,
                "again": native(api, ids, width),
                "full": native(api, ids),
            }
        )
    result["orders"] = api("end")
    return result


def measure(zone):
    need(socket.if_nameindex() == [(1, "lo")] and Path.cwd() == Path("/lab"))
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        prepare(folder)
        with (
            patch.object(runtime, "HERE", folder),
            runtime.store(zone, bytecode=True) as ask,
        ):
            return study(ask, zone)


if __name__ == "__main__":
    pins = sources()
    stores = [measure(zone) for zone in ("UTC", "Asia/Seoul")]
    need(sources() == pins)
    print(json.dumps({"sources": pins, "stores": stores}, separators=(",", ":")))
