"""Raw Store API responses in a temporary Woo installation. Never contact a public shop."""

import argparse
import hashlib
import json
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from threading import BoundedSemaphore, Lock
from unittest.mock import patch

from tools.sale_times import require

from . import revisit_woo as woo

ROLE = "if ($role==='unsignalled_woo') {require __DIR__.'/../unsignalled_woo.php';exit(1);}\n"
PHASES = woo.PHASES
IDS = woo.IDS
PREFIX = "/wp-json/wc/store/v1/"
ADDRESS = {"country": "KR", "postcode": "04524", "city": "", "state": ""}
CUSTOMER = {"shipping_address": ADDRESS, "billing_address": ADDRESS}


@contextmanager
def fixture():
    """One temporary shop per process. Concurrent read calls, exclusive stage updates."""
    native = woo.native
    shop = native.shop
    original_store = native.runtime.store

    @contextmanager
    def routed(*args, **kwargs):
        # The temporary bootstrap only. Woo chooses the session handler at initialization.
        path = native.runtime.HERE / "bootstrap.php"
        require(
            path.parent.parent == Path("/tmp") and path.parent.name.startswith("tmp")
        )
        marker = "ob_start();"
        source = path.read_text()
        require(source.count(marker) == 1)
        before = """if ($role==='unsignalled_woo' && $input['op']==='rest') {
    $_SERVER['REQUEST_URI']='/wp-json/wc/store/v1/'.$input['route'];
    if ($input['token']!==null) {
        $_SERVER['REQUEST_METHOD']='POST';
        $_SERVER['HTTP_CART_TOKEN']=$input['token'];
    }
}
"""
        path.write_text(source.replace(marker, before + marker))
        with original_store(*args, **kwargs) as handle:
            yield handle

    @contextmanager
    def with_handle():
        nonlocal ask
        with shop() as original:
            ask = original[0]
            yield original

    ask = None
    with (
        patch.object(native, "ROLE", native.ROLE + ROLE),
        patch.object(native, "shop", with_handle),
        patch.object(native.runtime, "store", routed),
        woo.fixture() as previous,
        ThreadPoolExecutor(max_workers=4) as pool,
    ):
        gate = Lock()
        slots = BoundedSemaphore(4)
        last = None
        last_at = 0

        sessions = {}
        session_lock = Lock()

        def rest(command):
            name, verb, path, token, body = command
            require(name == "rest" and path.startswith(PREFIX))
            route = path[len(PREFIX) :]
            if route == "cart":
                require(verb == "GET" and token is None and body is None)
            else:
                require(verb == "POST" and isinstance(token, str))
                if route == "cart/update-customer":
                    require(body == CUSTOMER)
                else:
                    require(
                        route == "cart/add-item"
                        and body in [{"id": int(k), "quantity": 1} for k in IDS]
                    )
                with session_lock:
                    require(sessions.pop(token, None) == route)
            status, key, reply = ask(
                "unsignalled_woo", op="rest", route=route, token=token, body=body
            )
            if status in (200, 201) and route != "cart/add-item":
                require(isinstance(key, str) and key)
                with session_lock:
                    require(key not in sessions)
                    sessions[key] = (
                        "cart/update-customer" if route == "cart" else "cart/add-item"
                    )
            return status, key, reply

        def read(command):
            if isinstance(command, tuple):
                return rest(command)
            if command == "products":
                return ask("unsignalled_woo", op=command)
            op, _, key = command.partition(":")
            if key not in IDS:
                return None
            if op == "cart":
                return previous(command)
            return ask("unsignalled_woo", op=op, id=int(key))

        def change(phase):
            nonlocal last, last_at
            if phase == "reprice":
                require(last in ("close", "reprice"))
                if last == "close":
                    require(ask("revisit_woo", op="sale_again")["active"])
                    require(ask("terms", cost=2500, threshold=100000)["fee"] == 2500)
                time.sleep(max(0, last_at + 1.01 - time.time()))
                export = ask("lead_woo", op="export", small=True)
                items = dict(
                    zip(
                        IDS, pool.map(lambda k: previous("cart:" + k), IDS), strict=True
                    )
                )
                require(all(items.values()) and export["at"] > last_at)
                row = {
                    "csv": export["csv"],
                    "at": export["at"],
                    "cost": 2500,
                    "items": items,
                }
            else:
                require(last != "reprice")
                row = previous(phase)
            last, last_at = phase, row["at"]
            return row

        def get(command):
            reading = (
                isinstance(command, tuple)
                or command == "products"
                or command.startswith(("detail:", "quote:", "cart:"))
            )
            n = 1 if reading else 4
            with gate:
                for _ in range(n):
                    slots.acquire()
            try:
                return read(command) if reading else change(command)
            finally:
                for _ in range(n):
                    slots.release()

        yield get


def session(f, key):
    token = None
    codes = []
    for verb, path, body in (
        ("GET", "cart", None),
        ("POST", "cart/update-customer", CUSTOMER),
        ("POST", "cart/add-item", {"id": int(key), "quantity": 1}),
    ):
        code, token, obj = f(("rest", verb, PREFIX + path, token, body))
        codes.append(code)
        require(code in (200, 201))
        if path != "cart/add-item":
            require(obj["items"] == [])
    require(
        obj["shipping_address"]["postcode"] == ADDRESS["postcode"]
        and obj["items"][0]["id"] == int(key)
    )
    return codes, obj


REPORT = woo.REPORT.with_name("unsignalled-woo.json")
STEPS = PHASES + ("close", "reprice")


def digest(obj):
    return hashlib.sha256(
        json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def summary(raw, key):
    require(
        raw["items_count"] == 1
        and len(raw["items"]) == 1
        and raw["coupons"] == raw["errors"] == []
    )
    item = raw["items"][0]
    require(item["id"] == int(key) and item["quantity"] == 1)
    require(
        raw["shipping_address"]["country"] == "KR"
        and raw["shipping_address"]["postcode"] == ADDRESS["postcode"]
    )
    require(
        raw["needs_shipping"]
        and raw["has_calculated_shipping"]
        and len(raw["shipping_rates"]) == 1
    )
    rates = [r for r in raw["shipping_rates"][0]["shipping_rates"] if r["selected"]]
    t = raw["totals"]
    require(len(rates) == 1 and rates[0]["price"] == t["total_shipping"])
    require(
        t["currency_code"] == "KRW"
        and t["currency_minor_unit"] == 0
        and t["total_discount"] == t["total_tax"] == "0"
    )
    require(item["totals"]["line_total"] == t["total_items"])
    return {
        "sku": item["sku"],
        "unit": int(t["total_items"]),
        "shipping": int(t["total_shipping"]),
        "fee": int(t["total_fees"]),
        "total": int(t["total_price"]),
    }


def measure():
    data = {}
    with fixture() as f, ThreadPoolExecutor(max_workers=8) as pool:
        for stage in STEPS:
            start = woo.native.now()
            snap = f(stage)
            list_job = pool.submit(f, "products")
            quotes = {k: pool.submit(f, "quote:" + k) for k in IDS}
            carts = {k: pool.submit(session, f, k) for k in IDS}
            details = {k: pool.submit(f, "detail:" + k) for k in IDS}
            products = list_job.result()
            checks = {}
            for key, p in zip(IDS, products, strict=True):
                d = details[key].result()
                q = quotes[key].result()
                status, c = carts[key].result()
                selected, automatic = summary(q, key), summary(c, key)
                require(p == d and p["id"] == int(key) and p["sku"] == selected["sku"])
                require(selected == automatic == snap["items"][key])
                checks[key] = {
                    "price": int(p["prices"]["price"]),
                    "detail_equal": p == d,
                    "explicit": selected,
                    "three_step": automatic,
                    "status": status,
                }
            require(f("cart:11") == snap["items"]["11"])
            data[stage] = {
                "start_ms": start,
                "end_ms": woo.native.now(),
                "public_sha256": digest(products),
                "csv_sha256": hashlib.sha256(snap["csv"].encode()).hexdigest(),
                "checks": checks,
            }
            print(stage, [v["explicit"]["total"] for v in checks.values()], flush=True)
        require(all(f(mode + ":15") is None for mode in ("quote", "detail", "cart")))
    return {"phases": data, "orders": 0}


def grade(data):
    baseline = json.loads(woo.REPORT.read_bytes())
    woo.grade(baseline)
    phases = data["phases"]
    require(tuple(phases) == STEPS and data["orders"] == 0)
    last = 0
    for stage, entry in phases.items():
        require(last <= entry["start_ms"] < entry["end_ms"])
        last = entry["end_ms"]
        reference = {"close": "before", "reprice": "shipping"}.get(stage, stage)
        rows = baseline["phases"][reference]["copy"]["items"]
        require(tuple(entry["checks"]) == IDS)
        for k, row in entry["checks"].items():
            require(row["detail_equal"] and row["status"] == [200, 200, 201])
            require(
                row["explicit"] == row["three_step"] == rows[k]
                and row["price"] == rows[k]["unit"]
            )
    require(len({entry["public_sha256"] for entry in phases.values()}) == 2)
    require(len({entry["csv_sha256"] for entry in phases.values()}) == 4)
    for a, b in (
        ("sale", "shipping"),
        ("shipping", "fee"),
        ("sale_again", "shipping_again"),
    ):
        for key in ("csv_sha256", "public_sha256"):
            require(phases[a][key] == phases[b][key])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true")
    if parser.parse_args().measure:
        data = measure()
        grade(data)
        REPORT.write_text(json.dumps(data, indent=1) + "\n")
    grade(json.loads(REPORT.read_bytes()))
