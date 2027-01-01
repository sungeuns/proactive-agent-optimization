"""Read-only comparison after fixture setup. Run solely in an unshared namespace."""

import gzip
import json
import socket
import sys
import tempfile
import time
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_firstbasket_native_live as live

runtime = live.runtime
ROOT = runtime.ROOT
PLAN = ROOT / "research/catch-renew-firstbasket-native-plan.ko.md"
RUNNER = Path(__file__).with_name("catch_renew_firstbasket_native_run.sh")
PRICES = [36000, 37000, 37000, 37000, 5000, 6000, 7000, 8000, 9000, 10000]
SIZES = (1, 2, 3, 5, 10)
STEPS = (
    ("edge", 0, 5000, 110000, True),
    ("below", -1, 5000, 110000, True),
    ("above", 1, 5000, 110000, True),
    ("couponBelow", 2999, 5000, 110000, True),
    ("couponEdge", 3000, 5000, 110000, True),
    ("restored", 0, 5000, 110000, True),
    ("threshold", 0, 5000, 110001, True),
    ("delivery", 0, 5001, 110001, True),
    ("thresholdBack", 0, 5000, 110000, True),
    ("out", 0, 5000, 110000, False),
    ("back", 0, 5000, 110000, True),
    ("short", 0, 5000, 110000, True),
)
FIELDS = "id,sku,type,has_options,is_purchasable,is_password_protected,is_on_backorder,is_in_stock,on_sale,prices.price,prices.currency_code,prices.currency_minor_unit"
CART_FIELDS = "items,items_count,shipping_address,shipping_rates,needs_shipping,has_calculated_shipping,totals,coupons,fees,errors"


def need(value):
    if not value:
        raise ValueError("Unexpected native store condition")


def sources():
    files = [
        PLAN,
        RUNNER,
        Path(__file__),
        Path(live.__file__),
        Path(live.previous.__file__),
        live.HERE / "catch_renew_firstinbox_store.php",
        Path(runtime.__file__),
        live.HERE / "woo/bootstrap.php",
    ]
    return {
        str(f.resolve().relative_to(ROOT)): sha256(f.read_bytes()).hexdigest()
        for f in files
    }


def prepare(folder):
    live.prepare(folder)
    path = folder / "store.php"
    text = path.read_text()
    marker = "        $res=apply_filters('rest_post_dispatch',rest_do_request($req),rest_get_server(),$req);"
    need(text.count(marker) == 2)
    text = text.replace(
        marker,
        """        if (isset($GLOBALS['input']['cart_fields'])) {
            ib_ok($payload===null && $route==='');
            $req->set_query_params(['_fields'=>$GLOBALS['input']['cart_fields']]);
        }
"""
        + marker,
    )
    path.write_text(text)


def size(raw):
    return [len(raw), len(gzip.compress(raw, compresslevel=6, mtime=0))]


def study(ask, zone):
    def api(op, **opts):
        return ask("firstinbox", op=op, **opts)

    ids = api("seed", prices=PRICES)["ids"]
    need(len(ids) == len(set(ids)) == 10 and ids == sorted(ids))

    def catalog(count=None, fields=False):
        options = {}
        if count:
            options["include"] = ids[:count]
        if fields:
            options["fields"] = FIELDS
        trace = api("products", **options)
        raw = trace.pop().encode()
        need(len(raw) == trace[3])
        rows = []
        for item in json.loads(raw):
            slot = ids.index(item["id"])
            need(item["sku"] == f"INBOX-{slot}" and item["type"] == "simple")
            need(item["has_options"] is False and item["is_purchasable"] is True)
            need(
                item["is_on_backorder"] is False
                and item["is_password_protected"] is False
            )
            p = item["prices"]
            need(p["currency_code"] == "KRW" and p["currency_minor_unit"] == 0)
            rows.append([slot, int(p["price"]), item["is_in_stock"], item["on_sale"]])
        return [*trace, size(raw)[1], sha256(raw).hexdigest(), rows]

    def basket(key, slots=(), coupon=False, fields=False):
        opts = {"cart_fields": CART_FIELDS} if fields else {}
        row = api("basket", key=key, slots=slots, coupon=coupon, raw=True, **opts)
        raw = row.pop().encode()
        doc = json.loads(raw)
        if fields:
            need(set(doc) == set(CART_FIELDS.split(",")))
        need(
            doc["shipping_address"]["country"] == "KR"
            and doc["shipping_address"]["postcode"] == "04524"
        )
        need(
            doc["has_calculated_shipping"] and doc["needs_shipping"] and not doc["fees"]
        )
        need(
            len(doc["shipping_rates"]) == 1
            and len(doc["shipping_rates"][0]["shipping_rates"]) == 1
        )
        need(sum(x[1] for x in row[5]) == doc["items_count"])
        need(len(raw) == row[4] or slots)
        return [*row, size(raw)]

    def edit(change=0, fee=5000, stock=True, ttl=300):
        return api(
            "commit",
            prices=[PRICES[0] + change, *PRICES[1:]],
            stock=[stock] + [True] * 9,
            fee=fee,
            ttl=ttl,
        )

    out = {
        "version": ask("versions"),
        "ids": ids,
        "initial": edit(),
        "singles": [],
        "groups": [],
        "scenarios": {},
    }
    out["full"] = catalog()
    out["compact"] = catalog(fields=True)
    for i in range(10):
        out["singles"].append([basket(i, [i]), basket(i)])
    for n in SIZES if zone == "UTC" else SIZES[::-1]:
        key = 100 + n
        record = {
            "n": n,
            "setup": basket(key, list(range(n))),
            "included": catalog(n, True),
            "fullCart": basket(key),
            "reducedCart": basket(key, fields=True),
        }
        out["groups"].append(record)
    out["coupon"] = basket(200, [0, 1, 2], True)
    out["wrong"] = basket(201, [0, 1, 3])
    out["double"] = basket(202, [0, 0, 1])
    out["singleExtra"] = basket(203, [0, 1, 2, 4])
    print(zone, "collection", file=sys.stderr, flush=True)
    for index, (name, change, fee, threshold, stock) in enumerate(STEPS):
        if name in ("threshold", "delivery", "thresholdBack"):
            term = api("rates", fee=fee, threshold=threshold)
        else:
            term = edit(change, fee, stock, 5 if name == "short" else 300)
        result = {
            "term": term,
            "page": catalog(fields=True),
            "cart": basket(103),
            "coupon": basket(200),
        }
        if stock:
            result["fresh"] = basket(300 + index, [0, 1, 2])
        else:
            api("hide", value=True)
            result["hidden"] = catalog(fields=True)
            result["again"] = basket(103, fields=True)
            api("hide", value=False)
        out["scenarios"][name] = result
    end = term["until"]
    need(time.time() < end)
    time.sleep(max(0, end + 1.1 - time.time()))
    out["late"] = {
        "page": catalog(fields=True),
        "cart": basket(103),
        "fresh": basket(400, [0, 1, 2]),
    }
    out["orders"] = api("end")
    return out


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
    need(pins == sources())
    print(json.dumps({"sources": pins, "stores": stores}, separators=(",", ":")))
