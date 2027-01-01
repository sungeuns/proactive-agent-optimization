"""Use a disposable WooCommerce installation inside the seller shell runner."""

import json
import socket
import tempfile
import time
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from .woo import runtime

ROOT = runtime.ROOT
BASE = Path(__file__).resolve().parent
PLUGIN = ROOT / "tools/offerwatch_renew_watchlist_woo.php"
PLAN = ROOT / "research/catch-renew-watchlist-seller-plan.ko.md"
FIXTURE = BASE / "catch_renew_watchlist_seller.php"
SCRIPT = BASE / "catch_renew_watchlist_seller.sh"
ORIGINAL = runtime.unpack
BOOT = BASE / "woo/bootstrap.php"


def sources():
    return {
        str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest()
        for p in (
            Path(__file__),
            PLUGIN,
            PLAN,
            FIXTURE,
            SCRIPT,
            BOOT,
            Path(runtime.__file__),
        )
    }


def unpack(dest):
    ORIGINAL(dest)
    (dest / "wordpress/wp-content/plugins" / PLUGIN.name).write_bytes(
        PLUGIN.read_bytes()
    )


def need(v):
    if not v:
        raise ValueError("Invalid local seller run")


def stamp(t):
    time.sleep(max(0, t + 0.05 - time.time()))
    need(int(time.time()) == t)


def measure(run):
    def call(op, **kwargs):
        return run("native_feed", op=op, **kwargs)

    version = run("versions")
    ids = call("seed")
    a, b, c = ids[:3]
    seen = {}

    def record(name, op="read", allow=(b, a), **kwargs):
        data = dict(op=op, id=a, ids=allow, **kwargs)
        seen[name] = {"input": data, **call(**data)}

    def product(name, **values):
        record(name, "write", values=values)

    def schedule(name, start=None, end=None, sale="95000"):
        product(name, date_on_sale_from=start, date_on_sale_to=end, sale_price=sale)

    def setting(name, key, value):
        record(name, "setting", name_key=key, value=value)

    def method(name, **values):
        record(name, "method", values=values)

    record("beforeActivation")
    activation = call("activate")
    for label, allow in [
        ("unconfigured", None),
        ("empty", []),
        ("text", [str(a)]),
        ("flag", [a, True]),
        ("duplicate", [a, a]),
        ("zero", [a, 0]),
        ("high", [a, 2147483648]),
        ("map", {"first": a}),
        ("limit", ids[::-1]),
        ("overflow", ids + [2147483647]),
        ("one", [a]),
        ("unknown", [2147483647]),
    ]:
        record(label, allow=allow)
    record("query", allow=[a], query={"ids": [b, c], "id": b})
    record("regular", "rate")
    future = int(time.time()) + 7200
    schedule("reserved", future, future + 240)
    schedule("shortened", future, future + 120)
    schedule("postponed", future + 60, future + 240)
    schedule("cancel", sale="")
    schedule("noEnd", future, None)
    schedule("noDates")
    schedule("expired", future - 7500, future - 7400)
    schedule("reset", sale="")
    product("sold", stock_quantity=0)
    product("restocked", stock_quantity=7)
    product("backorder", backorders="yes")
    product("hidden", backorders="no", catalog_visibility="hidden")
    product("draft", catalog_visibility="visible", status="draft")
    product("private", status="private")
    product("protected", status="publish", post_password="demo")
    product("taxable", post_password="", tax_status="taxable")
    product("badSku", tax_status="none", sku="bad sku")
    product("fraction", sku="WL-001", regular_price="120000.5")
    product("tooLarge", regular_price="1000000000000")
    product("normal", regular_price="120000")
    for label, key, value in [
        ("priceFilter", "woocommerce_product_get_price", "90000"),
        ("currencyFilter", "woocommerce_currency", "USD"),
        ("rateFilter", "woocommerce_package_rates", []),
        ("feeFilter", "woocommerce_cart_calculate_fees", None),
        ("stockFilter", "woocommerce_product_is_in_stock", False),
    ]:
        record(label, "filter", name_key=key, value=value)

    start = int(time.time()) + 3
    end = start + 6
    schedule("planned", start, end)
    stamp(start)
    record("pending")
    stamp(start + 1)
    record("started", "fire", action="start")
    record("live", "rate")
    stamp(end - 1)
    record("last")
    stamp(end)
    record("edge")
    stamp(end + 1)
    record("lag")
    record("ended", "fire", action="end")
    for label, key, value in [
        ("tax", "calc_taxes", "yes"),
        ("taxOff", "calc_taxes", "no"),
        ("coupons", "enable_coupons", "yes"),
        ("couponsOff", "enable_coupons", "no"),
        ("shippingOff", "ship_to_countries", "disabled"),
        ("shippingOn", "ship_to_countries", ""),
        ("legacy", "free_shipping_settings", {"enabled": "yes"}),
        ("legacyOff", "free_shipping_settings", {"enabled": "no"}),
        ("pickup", "pickup_location_settings", {"enabled": "yes"}),
        ("pickupOff", "pickup_location_settings", {"enabled": "no"}),
    ]:
        setting(label, key, value)
    for label, value in [
        ("raise", "8000"),
        ("drop", "3000"),
        ("formula", "5000 * [qty]"),
        ("zeroCost", "0"),
        ("fractionalCost", "3000.5"),
        ("overflowCost", "1000000000000"),
        ("restore", "5000"),
    ]:
        method(label, cost=value)
        if label in {"raise", "drop", "restore"}:
            record(label + "Native", "rate")
    method("shippingTax", tax_status="taxable")
    method("classCost", tax_status="none", class_cost_1="900")
    method("noClassCost", class_cost_1="", no_class_cost="100")
    method("blankTitle", no_class_cost="", title="")
    method("clean", title="Delivery")
    for change in ("free", "postcode", "country", "default", "extra"):
        record(change, "zone", change=change)
        record(change + "Restored", "rate")
    schedule("gridStart", start, future)
    for fee in range(500, 10501, 500):
        record(f"grid{fee}", "rate", fee=str(fee))
    method("gridReset", cost="5000")
    schedule("gridCancel", sale="")
    record("repeatedSku", "duplicate", other=c, allow=(c, a))
    return {
        "version": version,
        "sources": sources(),
        "packages": runtime.PACKAGES,
        "activation": activation,
        "ids": ids,
        "events": seen,
        "future": future,
        "start": start,
        "end": end,
    }


def main():
    need(ROOT == Path("/lab") and {x[1] for x in socket.if_nameindex()} == {"lo"})
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        template = BOOT.read_text()
        marker = "require ABSPATH.'wp-settings.php';"
        need(template.count(marker) == 1)
        constants = """
if ($role === 'native_feed') {
    if (isset($input['ids'])) define('OFFERWATCH_WATCHLIST_IDS',$input['ids']);
}
"""
        (root / "bootstrap.php").write_text(
            template.replace(marker, constants + marker)
        )
        (root / "native_feed.php").write_bytes(FIXTURE.read_bytes())
        with (
            patch.object(runtime, "HERE", root),
            patch.object(runtime, "unpack", unpack),
            runtime.store(bytecode=True) as run,
        ):
            print(json.dumps(measure(run), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
