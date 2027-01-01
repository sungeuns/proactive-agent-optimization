"""Exercise Bulletin through WordPress dispatch in a private, disposable shop."""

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
PLUGIN = ROOT / "tools/offerwatch_renew_bulletin_woo.php"
PLAN = ROOT / "research/catch-renew-bulletin-seller-plan.ko.md"
FIXTURE = BASE / "catch_renew_bulletin_seller.php"
SCRIPT = BASE / "catch_renew_bulletin_seller.sh"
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
        raise ValueError("Bulletin seller evidence mismatch")


def stamp(t):
    time.sleep(max(0, t + 0.05 - time.time()))
    need(int(time.time()) == t)


def sale(begin=None, end=None, amount="95000"):
    return {"date_on_sale_from": begin, "date_on_sale_to": end, "sale_price": amount}


def measure(run):
    def request(**kwargs):
        return run("native_feed", **kwargs)

    version = run("versions")
    ids = request(op="seed")
    a, b, c, d = ids[:4]
    seen = {}

    def probe(name, *changes, allow=(d, c, b, a), **kwargs):
        inputs = {"op": "probe", "set": changes, "first": a, "ids": allow, **kwargs}
        seen[name] = {"input": inputs, **request(**inputs)}

    probe("before")
    activation = request(op="activate")
    limit = ids[:4] + list(range(2000000000, 2000000996))
    for name, allow in [
        ("unset", None),
        ("empty", []),
        ("bool", [True]),
        ("list", {"k": a}),
        ("text", [str(a)]),
        ("duplicate", [a, b, a]),
        ("negative", [-a]),
        ("zero", [0]),
        ("upper", [2147483648]),
        ("limit", limit[::-1]),
        ("over", limit + [d + 100]),
    ]:
        probe(name, allow=allow)
    probe("query", allow=[a], query={"id": b, "ids": [c], "catalog": True, "limit": 0})
    future = int(time.time()) + 7200
    early = future - 600
    live = future - 8000
    off = sale(amount="")
    probe("aOnly", ([a], sale(future, future + 60)))
    probe("aRevised", ([a], sale(future, future + 180, "75123")))
    probe("bInstead", ([a], off), ([b], sale(future, future + 60, "82345")))
    probe("two", ([a], sale(early, future)))
    probe("twoExcludingFirst", allow=[d, c, b])
    probe("twoHidden", ([a], {"catalog_visibility": "hidden"}))
    probe("twoPrivate", ([a], {"catalog_visibility": "visible", "status": "private"}))
    probe("twoDraft", ([a], {"status": "draft"}))
    probe("twoPassword", ([a], {"status": "publish", "post_password": "hidden"}))
    probe("twoUnscheduled", ([a], {"post_password": "", **sale(early, None)}))
    probe("twoPostpone", ([a], sale(future + 5, future + 240)))
    probe("twoCancel", ([a, b], off))
    probe("noDates", ([a], sale()))
    probe("normal", ([a], off))
    start = int(time.time()) + 3
    end = start + 5
    probe("announced", ([a], sale(start, end)))
    for k, t in [("first", start), ("last", end - 1), ("edge", end), ("lag", end + 1)]:
        stamp(t)
        probe(k)
    probe("eligible", ([a, c], sale(live, future)), ([b], sale(future, future + 120)))
    probe("out", ([a], {"stock_quantity": 0}))
    probe("restore", ([a], {"stock_quantity": 7}))
    probe("class", ([a], {"tax_status": "taxable"}))
    probe("backorder", ([a], {"tax_status": "none", "backorders": "yes"}))
    probe("badSku", ([a], {"backorders": "no", "sku": "bad sku"}))
    probe("valid", ([a], {"sku": "BU-001"}))
    for label, k, v in [
        ("priceFilter", "woocommerce_product_get_price", "99999"),
        ("shippingFilter", "woocommerce_package_rates", []),
        ("currency", "woocommerce_currency", "EUR"),
        ("fees", "woocommerce_cart_calculate_fees", None),
        ("stockFilter", "woocommerce_product_is_in_stock", False),
    ]:
        probe(label, filter=[k, v])
    for label, k, v in [
        ("tax", "calc_taxes", "yes"),
        ("taxOff", "calc_taxes", "no"),
        ("coupons", "enable_coupons", "yes"),
        ("couponsOff", "enable_coupons", "no"),
        ("shipOff", "ship_to_countries", "disabled"),
        ("shipOn", "ship_to_countries", ""),
    ]:
        probe(label, setting=[k, v])
    for label, values in [
        ("feeRaise", {"cost": "5001"}),
        ("formula", {"cost": "5000*[qty]"}),
        ("free", {"cost": "0"}),
        ("fractional", {"cost": "3.1"}),
        ("feeClass", {"cost": "5000", "class_cost_1": "100"}),
        ("reset", {"class_cost_1": ""}),
    ]:
        probe(label, shipping=values)
    # Three hundred and five products, a tie at the cut, a newer and an older start.
    for n in [299, 300, 301]:
        i = 0 if n == 299 else n - 1
        probe(f"active{n}", (ids[i:n], sale(live, future)), allow=ids[::-1])
    probe(
        "mixed",
        (ids[301:303], sale(live + 60, future, "91000")),
        ([ids[303]], sale(live - 60, future)),
        ([ids[304]], sale(future, future + 60)),
        allow=ids,
    )
    probe("withdraw", ([ids[301]], off), ([ids[302]], {"stock_quantity": 0}), allow=ids)
    probe("backTo300", ([a, b, c], off), allow=ids)
    return {
        "version": version,
        "sources": sources(),
        "packages": runtime.PACKAGES,
        "ids": ids,
        "activation": activation,
        "events": seen,
        "start": start,
        "end": end,
        "future": future,
    }


def main():
    need(ROOT == Path("/lab") and socket.if_nameindex() == [(1, "lo")])
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        template = BOOT.read_text()
        marker = "require ABSPATH.'wp-settings.php';"
        need(template.count(marker) == 1)
        constants = """
if ($role === 'native_feed' && isset($input['ids'])) {
    define('OFFERWATCH_BULLETIN_IDS', $input['ids']);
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
            print(json.dumps(measure(run), separators=(",", ":")))


if __name__ == "__main__":
    main()
