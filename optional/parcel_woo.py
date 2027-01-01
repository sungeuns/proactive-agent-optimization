"""One registered product, separate anonymous Woo carts and independently replayable totals."""

import argparse
import json
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from .woo import runtime

REPORT = runtime.ROOT / "results/parcel-woo.json"
COMPARE = REPORT.with_name("parcel-woo-extension.json")
FIRST = REPORT.with_name("parcel-woo-first.json")
LIMIT = 100000
PROFILE = "KR-single-no-extras-v1"
DESTINATIONS = {"ordinary": "04524", "special": "99999"}
LOAD = """
if ($role==='parcel' && isset($input['approval'])) {
    define('OFFERWATCH_DELIVERY',$input['approval']);
    $folder=ABSPATH.'wp-content/mu-plugins';
    $target=$folder.'/offerwatch-delivery.php';
    if (!is_dir($folder) && !mkdir($folder,0700)) exit(1);
    if (!is_file($target) && !copy(__DIR__.'/../../woocommerce/offerwatch-delivery/offerwatch-delivery.php',$target)) exit(1);
}
"""


def check(ok, why):
    if not ok:
        raise ValueError(why)


@contextmanager
def shop():
    original = runtime.HERE
    source = (original / "bootstrap.php").read_text()
    branch = "if ($role==='parcel') {require __DIR__.'/../parcel_woo.php'; ow_reply(parcel_run($input));}\n"
    for marker, prefix in [
        ("if ($role==='store_return')", branch),
        ("require ABSPATH.'wp-settings.php';", LOAD),
    ]:
        check(source.count(marker) == 1, "Unexpected lab entry point")
        source = source.replace(marker, prefix + marker)
    source = source.replace("__DIR__", "'" + str(original).replace("'", "\\'") + "'")
    with (
        tempfile.TemporaryDirectory(dir="/tmp") as root,
        patch.object(runtime, "HERE", Path(root)),
    ):
        (Path(root) / "bootstrap.php").write_text(source)
        with runtime.store(zone="Asia/Seoul", bytecode=True) as ask:
            yield ask


def conditions(
    price=97000,
    methods=None,
    minimum=100000,
    *,
    stock=True,
    hide=True,
    postal=None,
    tax=False,
    hook="",
    class_extra=False,
    sale=None,
    regular=125000,
):
    return {
        "price": price,
        "methods": ["free", 4000] if methods is None else methods,
        "minimum": minimum,
        "stock": stock,
        "hide": hide,
        "postal": postal,
        "tax": tax,
        "hook": hook,
        "class_extra": class_extra,
        "sale": sale,
        "regular": regular,
    }


def scenarios(start):
    active = [start - 180, start + 3600]
    yield "registered", conditions(105000)
    yield "price_drop", conditions()
    yield "shipping_drop", conditions(minimum=97000)
    yield "below_by_one", conditions(96999, minimum=97000)
    yield "at_budget", conditions(methods=["free", 3000])
    yield "over_by_one", conditions(methods=["free", 3001])
    yield "flat_only", conditions(methods=[3000])
    yield "free_only", conditions(methods=["free"], minimum=97000)
    yield "threshold_unmet", conditions(methods=["free"])
    yield "no_shipping", conditions(methods=[])
    yield "out_of_stock", conditions(methods=[1000], stock=False)
    yield "two_paid", conditions(methods=[4500, 3000])
    yield "both_cheap", conditions(methods=[3000, 1000])
    yield (
        "free_visible_first",
        conditions(methods=["free", 4500], minimum=97000, hide=False),
    )
    yield (
        "free_visible_last",
        conditions(methods=[4500, "free"], minimum=97000, hide=False),
    )
    yield "free_hidden", conditions(methods=[4500, "free"], minimum=97000)
    yield "postal_more", conditions(methods=[1000], postal=[4500])
    yield "postal_less", conditions(methods=[4500], postal=[1000])
    yield "postal_block", conditions(methods=[1000], postal=[])
    yield "class_unused", conditions(methods=[1000], class_extra="unassigned")
    yield "class_extra", conditions(methods=[1000], class_extra="assigned")
    yield "formula", conditions(methods=["formula"])
    yield "pack_fee", conditions(methods=[1000], hook="fee")
    yield "cart_fee", conditions(methods=[1000], hook="cart_fee")
    yield "rate_hook", conditions(methods=[1000], hook="remote")
    yield "tax", conditions(methods=[1000], tax=True)
    yield "tax_threshold", conditions(methods=["free", 1000], tax=True)
    yield "sale_paid", conditions(sale=active)
    yield "sale_free", conditions(sale=active, minimum=97000)
    replacement = [start - 60, int(time.time()) + 8]
    yield "sale_replaced", conditions(sale=replacement, minimum=97000)
    yield "sale_ended", conditions(sale=replacement, minimum=97000)
    future = [int(time.time()) + 6, start + 3600]
    yield "future", conditions(price=96999, regular=100000, sale=future)
    yield "future_live", conditions(price=96999, regular=100000, sale=future)


def now():
    return time.time_ns() // 1_000_000


def measure(extension):
    with shop() as ask, ThreadPoolExecutor(max_workers=3) as pool:
        seed = ask("parcel", op="setup")
        auth = {
            "profile": PROFILE,
            "until": seed["start"] + 3600,
            "items": {str(seed["id"]): "OW-PARCEL"},
        }
        extra = {"approval": auth} if extension else {}

        def probe(op, **kw):
            return ask("parcel", op=op, **extra, **kw)

        rows = {}
        for i, (name, spec) in enumerate(scenarios(seed["start"])):
            write = None
            if name == "sale_ended":
                time.sleep(max(0, spec["sale"][1] + 1.05 - time.time()))
            elif name == "future_live":
                time.sleep(max(0, spec["sale"][0] + 1.05 - time.time()))
            else:
                write = probe("set", spec=spec)
            begin = now()
            challenge = f"{i + 1:032x}"
            public = pool.submit(probe, "read", check=challenge)
            outcomes = {
                k: pool.submit(probe, "cart", postal=v) for k, v in DESTINATIONS.items()
            }
            read = public.result()
            carts = {k: v.result() for k, v in outcomes.items()}
            end = now()
            rows[name] = {
                "spec": spec,
                "write": write,
                "begin": begin,
                "end": end,
                "public": read,
                "check": challenge,
                "carts": carts,
            }
            print(
                name,
                read["view"]["prices"]["price"],
                read["delivery"],
                [
                    c.get("auto", {}).get("price", c.get("rejected"))
                    for c in carts.values()
                ],
                flush=True,
            )
        return {
            "versions": ask("versions"),
            "seed": seed,
            "approval": auth if extension else None,
            "extension_sha256": rows["registered"]["public"]["module"],
            "orders": ask("orders")["count"],
            "samples": rows,
        }


def totals(row, unit):
    """A total without an available and selected delivery method is not a shipping quote."""
    check(row["items"] == unit and row["discount"] == 0, "wrong unit or discount")
    check(
        row["tax"] == row["items_tax"] + (row["shipping_tax"] or 0) + row["fees_tax"],
        "unreconciled tax",
    )
    check(
        row["price"] == unit + (row["shipping"] or 0) + row["fees"] + row["tax"],
        "unreconciled price",
    )
    if not row["selected"]:
        return None
    check(row["needs_shipping"] and type(row["shipping"]) is int, "missing rate")
    return row["price"]


def audit_cart(cart, unit, stock):
    if not stock:
        check(
            cart
            == {"status": 400, "rejected": "woocommerce_rest_product_out_of_stock"},
            "stock not rejected",
        )
        return None, None
    auto = cart["auto"]
    amount = totals(auto, unit)
    options = cart["trials"]
    check(
        [[trial["selected"], trial["shipping"]] for trial in options] == auto["rates"],
        "rates changed",
    )
    if not options:
        check(
            amount is None and auto["selected"] is None, "no method should be selected"
        )
        return None, None
    check(
        auto["calculated"] and [auto["selected"], auto["shipping"]] in auto["rates"],
        "no selected rate",
    )
    amounts = {s["selected"]: totals(s, unit) for s in options}
    check(
        len(amounts) == len(options) and amounts[auto["selected"]] == amount,
        "unstable default",
    )
    return amount, min(amounts.values())


def public_rule(unit, spec):
    """Counterfactual from generic country terms, before consulting a cart or the plugin."""
    if not spec["stock"]:
        return None
    if "free" in spec["methods"] and unit >= spec["minimum"]:
        return unit
    flat = [n for n in spec["methods"] if type(n) is int]
    return unit + min(flat) if flat else None


def verify_view(report, row):
    spec = row["spec"]
    raw = row["public"]
    view = raw["view"]
    check(raw["module"] == report["extension_sha256"], "changed module")
    check(
        view["id"] == report["seed"]["id"]
        and view["sku"] == "OW-PARCEL"
        and view["type"] == "simple",
        "wrong product",
    )
    check(
        row["begin"] // 1000 <= raw["begin"] <= raw["finish"] <= row["end"] // 1000,
        "mismatched timestamps",
    )
    active = False
    if spec["sale"]:
        a, b = spec["sale"]
        check([raw["from"], raw["to"]] == [a, b], "wrong schedule")
        active = a * 1000 <= row["begin"] and row["end"] < b * 1000
        check(
            active or row["end"] < a * 1000 or row["begin"] >= (b + 1) * 1000,
            "unstable price window",
        )
    price = view["prices"]
    unit = int(price["price"])
    check(
        price["currency_code"] == "KRW" and price["currency_minor_unit"] == 0,
        "wrong unit",
    )
    check(
        unit == (spec["regular"] if spec["sale"] and not active else spec["price"]),
        "unexpected public price",
    )
    check(
        view["on_sale"] is active
        and view["is_in_stock"] is spec["stock"]
        and not view["is_on_backorder"],
        "wrong product state",
    )
    value = raw["delivery"]
    auth = report["approval"]
    if not auth:
        check(value is None, "unexpected extension")
    if not value:
        return unit, None
    check(
        value["profile"] == auth["profile"] == PROFILE
        and value["check"] == row["check"],
        "wrong request",
    )
    check(
        value["id"] == view["id"]
        and value["sku"] == view["sku"] == auth["items"][str(view["id"])],
        "misbound product",
    )
    check(
        value["unit"] == unit and value["total"] == unit + value["shipping"],
        "bad estimate",
    )
    check(
        [value["sale_from"], value["sale_end"]] == (spec["sale"] if active else [0, 0]),
        "misbound sale",
    )
    check(
        raw["begin"] <= value["read"] <= raw["finish"]
        and value["read"] < value["until"] <= auth["until"],
        "stale response",
    )
    if active:
        check(value["until"] <= spec["sale"][1], "overruns sale")
    return unit, value["total"]


def affordable(price):
    return price is not None and price <= LIMIT


def grade(report):
    check(
        report["orders"] == 0 and report["versions"]["woocommerce"] == "11.4.1",
        "wrong store",
    )
    result = {"carts": 0, "choices": 0, "valid": 0, "within": 0, "alternative_only": 0}
    methods = {
        key: {
            "answers": 0,
            "exact": 0,
            "within": 0,
            "false_positive": 0,
            "miss": 0,
            "abstain_valid": 0,
            "wrong": [],
        }
        for key in ("item", "generic", "estimate")
    }
    last = 0
    for i, (name, row) in enumerate(report["samples"].items()):
        check(
            last < row["begin"] <= row["end"] and row["check"] == f"{i + 1:032x}",
            "out of sequence",
        )
        last = row["end"]
        unit, value = verify_view(report, row)
        spec = row["spec"]
        check(set(row["carts"]) == set(DESTINATIONS), "missing destination")
        for loc, cart in row["carts"].items():
            auto, best = audit_cart(cart, unit, spec["stock"])
            result["carts"] += 1
            result["choices"] += len(cart.get("trials", []))
            result["valid"] += auto is not None
            result["within"] += affordable(auto)
            result["alternative_only"] += affordable(best) and not affordable(auto)
            candidates = {
                "item": unit if spec["stock"] else None,
                "generic": public_rule(unit, spec),
                "estimate": value,
            }
            for key, predicted in candidates.items():
                stats = methods[key]
                if predicted is None:
                    stats["abstain_valid"] += affordable(auto)
                    continue
                stats["answers"] += 1
                stats["exact"] += predicted == auto
                stats["within"] += affordable(auto) and affordable(predicted)
                stats["false_positive"] += affordable(predicted) and not affordable(
                    auto
                )
                stats["miss"] += not affordable(predicted) and affordable(auto)
                if predicted != auto:
                    stats["wrong"].append([name, loc, predicted, auto])
    return result | {"methods": methods}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true")
    parser.add_argument("--extension", action="store_true")
    parser.add_argument(
        "--details",
        action="store_true",
        help="Show every discrepant total by condition and synthetic address",
    )
    args = parser.parse_args()
    path = COMPARE if args.extension else REPORT
    if args.measure:
        report = measure(args.extension)
        grade(report)
        path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    else:
        for source in [COMPARE] if args.extension else [REPORT, FIRST, COMPARE]:
            result = grade(json.loads(source.read_text()))
            if not args.details:
                for stats in result["methods"].values():
                    del stats["wrong"]
            print(source.name, json.dumps(result))


if __name__ == "__main__":
    main()
