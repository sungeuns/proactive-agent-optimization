"""Native shipping class rules vs three independent Woo guest carts. Disposable stores only."""

import argparse
import hashlib
import json
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlencode

from tools.sale_times import require

from . import pulse_sql, url_woo
from .woo import runtime

REPORT = runtime.ROOT / "results/parcel-woo-rank.json"
ENTRY = """
if ($role==='parcel_rank' && $input['op']==='cart') {
    $_SERVER['REQUEST_URI']='/wp-json/wc/store/v1/'.$input['route'];
    if ($input['token']!==null) {
        $_SERVER['REQUEST_METHOD']='POST';
        $_SERVER['HTTP_CART_TOKEN']=$input['token'];
    }
}
"""
ROLE = """
if ($role==='parcel_rank') {$ow_boot_sql=$wpdb->num_queries;require __DIR__.'/../parcel_woo_rank.php';exit(1);}
if ($role==='url_woo') {require __DIR__.'/../url_woo.php';ow_reply(uw_run($input));}
"""
PREFIX = "/wp-json/wc/"
ALLOWED = "id,sku,shipping_class,shipping_class_id,tax_status,virtual,price"
STORE = "store/v1/products"
V3 = "v3/products"
ZONES = "v3/shipping/zones"
HIDE = "v3/settings/shipping/woocommerce_shipping_hide_rates_when_free"


@contextmanager
def shop():
    base = runtime.HERE
    source = (base / "bootstrap.php").read_text()
    for marker, body in [
        ("if ($role==='store_return')", ROLE),
        (
            "$_SERVER['REMOTE_ADDR']='127.0.0.1';",
            ENTRY + url_woo.ENTRY.replace("$role==='url_woo'", "$role==='parcel_rank'"),
        ),
        ("    echo json_encode($data,", pulse_sql.CAPTURE),
    ]:
        require(source.count(marker) == 1)
        source = source.replace(marker, body + marker)
    source = source.replace("__DIR__", "'" + str(base).replace("'", "\\'") + "'")
    with (
        tempfile.TemporaryDirectory(dir="/tmp") as tmp,
        patch.object(runtime, "HERE", Path(tmp)),
    ):
        (Path(tmp) / "bootstrap.php").write_text(source)
        with runtime.store(zone="Asia/Seoul", bytecode=True) as ask:
            cfg = ask("parcel_rank", op="seed")
            ask("url_woo", op="style", style="normal")
            ask("url_woo", op="index", ids=cfg["ids"])
            yield ask, cfg


def conditions(**kw):
    return {
        "base": 1000,
        "a": 3000,
        "b": 1500,
        "c": 0,
        "type": "class",
        "requires": "min_amount",
        "minimum": 97501,
        "price": 97500,
        "swap": False,
        "hide": True,
        "postal": False,
    } | kw


def read(ask, cfg, route, manager=True, fields=None):
    query = {}
    if route in (STORE, V3):
        query = {
            "include": ",".join(map(str, cfg["ids"])),
            "per_page": 3,
            "orderby": "include",
        }
    if fields:
        query["_fields"] = fields
    uri = PREFIX + route + ("?" + urlencode(query, safe=",") if query else "")
    start = time.perf_counter_ns()
    r = ask("parcel_rank", op="get", uri=uri, manager=manager)
    r.update(wall_us=(time.perf_counter_ns() - start) // 1000, uri=uri)
    raw = r.pop("body")
    require(len(raw.encode()) == r["bytes"])
    r["digest"] = hashlib.sha256(raw.encode()).hexdigest()
    return r, json.loads(raw)


def quote(ask, uid, postal="04524"):
    require(postal in ("04524", "99999") and uid in (10, 11, 12))
    reqs = []
    token = None
    address = {"country": "KR", "postcode": postal, "state": "", "city": ""}
    for route, payload in (
        ("cart", None),
        (
            "cart/update-customer",
            {"shipping_address": address, "billing_address": address},
        ),
        ("cart/add-item", {"id": uid, "quantity": 1}),
    ):
        start = time.perf_counter_ns()
        result = ask("parcel_rank", op="cart", route=route, token=token, body=payload)
        result["wall_us"] = (time.perf_counter_ns() - start) // 1000
        token = result.pop("token")
        body = json.loads(result.pop("body"))
        reqs.append(result)
        require(not body["errors"] and not body["coupons"])
        if route != "cart/add-item":
            require(token and not body["items"])
    (line,) = body["items"]
    require(
        line["id"] == uid
        and line["quantity"] == 1
        and line["sku"] == "RANK-" + "ABC"[uid - 10]
    )
    require(body["shipping_address"]["postcode"] == postal)
    (pkg,) = body["shipping_rates"]
    rates = [
        [x["method_id"], int(x["price"]), x["selected"]] for x in pkg["shipping_rates"]
    ]
    t = body["totals"]
    require(t["currency_code"] == "KRW" and t["currency_minor_unit"] == 0)
    require(all(t["total_" + k] == "0" for k in ("tax", "fees", "discount")))
    return {
        "item": uid,
        "unit": int(t["total_items"]),
        "shipping": int(t["total_shipping"]) if rates else None,
        "total": int(t["total_price"]) if rates else None,
        "calculated": body["has_calculated_shipping"],
        "shown": int(t["total_price"]),
        "rates": rates,
        "calls": reqs,
    }


def routes(zone, classes):
    rates = "method_id,enabled,order," + ",".join(
        "settings." + field + ".value"
        for field in (
            "cost",
            "no_class_cost",
            *(f"class_cost_{key}" for key in dict.fromkeys(classes)),
            "type",
            "tax_status",
            "min_amount",
            "requires",
            "ignore_discounts",
        )
    )
    return {
        "products": (V3, ALLOWED),
        "zones": (ZONES, "id,order"),
        "locations": (f"{ZONES}/{zone}/locations", "type,code"),
        "methods": (f"{ZONES}/{zone}/methods", rates),
        "hide": (HIDE, "value"),
    }


BUDGET = 100000
IDS = [10, 11, 12]


def scenarios():
    return {
        "initial": conditions(),
        "flip_class_charge": conditions(a=1500, b=3000),
        "unassigned_only": conditions(a=1501, b=1501, c=1500),
        "nobody_by_one": conditions(a=1501, b=1501, c=1501),
        "revert": conditions(),
        "equal_threshold": conditions(minimum=97500),
        "one_less": conditions(minimum=97500, price=97499),
        "price_back": conditions(minimum=97500),
        "raise_minimum": conditions(),
        "swap_classes": conditions(swap=True),
        "single_order_type": conditions(type="order"),
        "base_high": conditions(base=2501),
        "base_restored": conditions(),
        "requires_coupon": conditions(minimum=97500, requires="both"),
        "formula": conditions(a="1501 * [qty]"),
        "also_show_paid": conditions(minimum=97500, hide=False),
        "blank_rate": conditions(base="", c=""),
        "postal_main": conditions(postal=True),
        "postal_other": conditions(postal=True),
    }


def snapshot(ask, cfg):
    evidence = {}
    resources = {}
    for key in ("products", "zones", "locations", "methods", "hide"):
        ids = [
            x["shipping_class_id"]
            for x in resources.get("products", [])
            if x["shipping_class_id"]
        ]
        zones = [x["id"] for x in resources.get("zones", []) if x["id"]]
        if key in ("locations", "methods") and len(zones) != 1:
            continue
        route, fields = routes(zones[0] if zones else 0, ids)[key]
        r, d = read(ask, cfg, route, fields=fields)
        require(r["status"] == 200)
        evidence[key] = r
        resources[key] = d if key != "hide" else {"value": d["value"]}
    return resources, evidence


def measure():
    with shop() as (ask, cfg):
        report = {
            "versions": ask("versions"),
            "ids": cfg["ids"],
            "guest": {},
            "steps": {},
        }
        require(cfg["ids"] == IDS)
        for name, spec in scenarios().items():
            print("measuring", name, flush=True)
            change = ask("parcel_rank", op="change", spec=spec)
            public, rows = read(ask, cfg, STORE, False)
            require(public["status"] == 200 and [x["id"] for x in rows] == IDS)
            require(
                all(
                    x["on_sale"]
                    and x["type"] == "simple"
                    and x["is_purchasable"]
                    and x["is_in_stock"]
                    and x["prices"]["currency_code"] == "KRW"
                    and x["prices"]["currency_minor_unit"] == 0
                    for x in rows
                )
            )
            if not report["guest"]:
                for key, (route, fields) in routes(cfg["zone"], cfg["classes"]).items():
                    r, d = read(ask, cfg, route, False, fields)
                    report["guest"][key] = [r["status"], d["code"]]
                full, d = read(ask, cfg, ZONES + "/" + str(cfg["zone"]) + "/methods")
                report["full_methods"] = full
                report["public_keys"] = sorted(rows[0])
            require(all(sorted(x) == report["public_keys"] for x in rows))
            public["products"] = [
                [x["id"], x["sku"], int(x["prices"]["price"])] for x in rows
            ]
            settings, metrics = snapshot(ask, cfg)
            start = time.perf_counter_ns()
            local = ask("parcel_rank", op="local")
            local["wall_us"] = (time.perf_counter_ns() - start) // 1000
            local["settings"] = json.loads(local.pop("body"))
            destination = "99999" if name == "postal_other" else "04524"
            carts = [quote(ask, i, destination) for i in IDS]
            report["steps"][name] = {
                "spec": spec,
                "change": change,
                "public": public,
                "settings": settings,
                "metrics": metrics,
                "local": local,
                "carts": carts,
            }
    return report


def won(value):
    require(
        type(value) is str
        and value.isascii()
        and value.isdecimal()
        and len(value) <= 12
        and str(int(value)) == value
    )
    return int(value)


def estimate(public, settings):
    """No seller inputs from the scenario or observed carts. Reject unsupported methods."""
    try:
        zones = [z for z in settings["zones"] if z["id"]]
        require(
            len(zones) == 1
            and settings["locations"] == [{"type": "country", "code": "KR"}]
        )
        require(settings["hide"]["value"] == "yes")
        methods = [m for m in settings["methods"] if m["enabled"] is True]
        require(
            len(methods) == 2
            and {m["method_id"] for m in methods} == {"flat_rate", "free_shipping"}
        )
        table = {
            m["method_id"]: {k: v["value"] for k, v in m["settings"].items()}
            for m in methods
        }
        paid, free = table["flat_rate"], table["free_shipping"]
        require(paid["tax_status"] == "none" and paid["type"] in ("class", "order"))
        require(free["requires"] == "min_amount" and free["ignore_discounts"] == "no")
        base, minimum = won(paid["cost"]), won(free["min_amount"])
        products = {x["id"]: x for x in settings["products"]}
        require(len(products) == len(settings["products"]) == len(public))
        require(sorted(products) == sorted(uid for uid, _, _ in public))
        out = []
        for uid, sku, unit in public:
            item = products[uid]
            require(
                item["sku"] == sku
                and item["tax_status"] == "none"
                and item["virtual"] is False
                and won(item["price"]) == unit
            )
            key = item["shipping_class_id"]
            require(
                type(key) is int
                and key >= 0
                and bool(key) == bool(item["shipping_class"])
            )
            extra = won(paid[f"class_cost_{key}"] if key else paid["no_class_cost"])
            out.append(0 if unit >= minimum else base + extra)
        return out
    except (KeyError, TypeError, ValueError):
        return None


def costs(metrics):
    return {
        "requests": len(metrics),
        "bytes": sum(r["bytes"] for r in metrics),
        "sql": sum(r["sql"]["total"] for r in metrics),
        "server_us": sum(r["server_us"] for r in metrics),
        "wall_us": sum(r["wall_us"] for r in metrics),
    }


def first(values):
    return next(
        (i for i, v in enumerate(values) if v is not None and v <= BUDGET), None
    )


def choose(row, shipping):
    return first(
        [
            item[2] + freight
            for item, freight in zip(row["public"]["products"], shipping, strict=True)
        ]
    )


def evaluate(rows):
    calibrated = [x["shipping"] for x in rows[0]["carts"]]
    policies = {
        "unit_only": lambda r: [0] * 3,
        "fixed_2500": lambda r: [2500] * 3,
        "fixed_4000": lambda r: [4000] * 3,
        # A counterfactual upper bound on how helpful one shared freight floor can be.
        "oracle_shared_floor": lambda r: [min(x["shipping"] for x in r["carts"])] * 3,
        "first_shipping": lambda r: calibrated,
        "class_and_minimum": lambda r: estimate(r["public"]["products"], r["settings"]),
        "sequential": None,
    }
    out = {}
    for name, method in policies.items():
        exact, wrong, none, substitute, miss = 0, 0, 0, 0, 0
        traffic = []
        for r in rows:
            cart = r["carts"]
            truth = first([x["total"] for x in cart])
            chosen = truth if method is None else choose(r, method(r))
            idx = (
                range(3 if truth is None else truth + 1)
                if method is None
                else ([] if chosen is None else [chosen])
            )
            for i in idx:
                traffic += cart[i]["calls"]
                wrong += int(cart[i]["total"] > BUDGET)
            if chosen is None:
                if truth is None:
                    none += 1
                else:
                    miss += 1
            elif chosen == truth:
                exact += 1
            elif cart[chosen]["total"] <= BUDGET:
                substitute += 1
        out[name] = {
            "correct_top": exact,
            "above_cap": wrong,
            "correct_none": none,
            "lower_rank": substitute,
            "missed_without_cart": miss,
            "cart_cost": costs(traffic),
        }
    return out


def verify(report):
    require(report["versions"]["woocommerce"] == "11.4.1" and report["ids"] == IDS)
    require(
        set(report["guest"]) == {"products", "zones", "locations", "methods", "hide"}
    )
    require(all(status == 401 for status, _ in report["guest"].values()))
    require(
        not set(report["public_keys"])
        & {"shipping_class_id", "shipping_class", "shipping_cost"}
    )
    require(set(report["steps"]) == set(scenarios()))
    group = []
    by_pick = {}
    hold = []
    for name, spec in scenarios().items():
        step = report["steps"][name]
        p = step["public"]
        require(p["status"] == 200 and len(p["products"]) == 3 and step["spec"] == spec)
        require(
            p["products"]
            == [
                [uid, "RANK-" + letter, spec["price"]]
                for uid, letter in zip(IDS, "ABC", strict=True)
            ]
        )
        require(all(r["status"] == 200 for r in step["metrics"].values()))
        require([x["item"] for x in step["carts"]] == IDS)
        for r in [
            p,
            step["local"],
            *step["metrics"].values(),
            *(q for c in step["carts"] for q in c["calls"]),
        ]:
            sql = r["sql"]
            require(sql["boot"] + sql["action"] + sql["shutdown"] == sql["total"])
            require(r["bytes"] > 0 and r["wall_us"] >= r["server_us"] > 0)
        for cart in step["carts"]:
            require([r["status"] for r in cart["calls"]] == [200, 200, 201])
            require(cart["unit"] == spec["price"])
            if cart["rates"]:
                require(
                    cart["calculated"]
                    and cart["unit"] + cart["shipping"]
                    == cart["total"]
                    == cart["shown"]
                )
                require(
                    [cost for _, cost, selected in cart["rates"] if selected]
                    == [cart["shipping"]]
                )
            else:
                require(cart["shipping"] is None and cart["total"] is None)
        fees = estimate(p["products"], step["settings"])
        require(estimate(p["products"], step["local"]["settings"]) == fees)
        if fees is None:
            hold.append(name)
            continue
        require(fees == [x["shipping"] for x in step["carts"]])
        if name != "one_less":
            by_pick.setdefault(p["digest"], set()).add(choose(step, fees))
        group.append(step)
    require(
        hold
        == [
            "requires_coupon",
            "formula",
            "also_show_paid",
            "blank_rate",
            "postal_main",
            "postal_other",
        ]
    )
    require(any(s == {0, 1, 2, None} for s in by_pick.values()))
    require(len(group) == 13)
    return {
        "eligible": len(group),
        "held": hold,
        "scores": evaluate(group),
        "merchant_api": costs([v for r in group for v in r["metrics"].values()]),
        "local_merchant": costs([r["local"] for r in group]),
        "public": costs([r["public"] for r in group]),
    }


def load():
    return json.loads(REPORT.read_bytes())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--measure",
        action="store_true",
        help="Replace observations using a fresh disposable store",
    )
    args = parser.parse_args()
    report = measure() if args.measure else load()
    summary = verify(report)
    if args.measure:
        REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
