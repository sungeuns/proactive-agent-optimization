"""A GET-only checkout preview for a new synthetic guest in a disposable WP site."""

import shutil

from . import lantern_pledge_shop as p
from .lantern_pledge_shop import api, millis, require, s, shop

PHP = "optional/lantern_desk.php"


def router(dest, source):
    path = p.router(dest, source)
    shutil.copyfile(
        s.lab.lab.ROOT / PHP, dest / "wordpress/wp-content/mu-plugins/lantern_desk.php"
    )
    needle = "elseif (!in_array($path,['cart','batch','cart/add-item'],true))"
    body = path.read_text()
    require(body.count(needle) == 1, "Router mismatch")
    path.write_text(
        body.replace(
            needle,
            """
elseif ($_SERVER['REQUEST_METHOD']==='GET' && $_SERVER['REQUEST_URI']==='/wp-json/wc/store/v1/checkout'
  && !empty($_SERVER['HTTP_CART_TOKEN']) && !empty($_SERVER['HTTP_NONCE'])
  && !isset($_SERVER['HTTP_COOKIE']) && !isset($_SERVER['HTTP_AUTHORIZATION'])
  && !isset($_SERVER['HTTP_X_HTTP_METHOD_OVERRIDE']) && empty($_SERVER['CONTENT_LENGTH'])) $allowed=['checkout'];
elseif (!in_array($path,['cart','batch'],true))""",
        )
    )
    return path


def control(ask, client, change):
    ask("versions", desk=change)
    return shop.store.read(client.metrics.with_name("desk.json"))


def read(box, route, ref=None):
    require(route in ("checkout", "cart") and box.headers, "Unapproved operation")
    start = millis()
    headers = dict(box.headers)
    if ref is not None:
        require(route == "checkout", "Wrong request")
        headers["X-OW-Desk"] = ref
    data, _, bill = box.client.send("GET", api.PREFIX + route, headers)
    finish = millis()
    require(bill["sessions"] == 0 and bill["http"] == 200, "Unexpected session")
    audit = shop.store.read(box.client.metrics.with_name("desk-read.json"))
    require(
        audit["route"] == api.PREFIX + route and start <= audit["stamp"] <= finish,
        "Unbound read",
    )
    cart = data["__experimentalCart"] if route == "checkout" else data
    if route == "checkout":
        require(
            data["status"] == "checkout-draft"
            and data["order_id"] == 0
            and data["order_key"] == ""
            and data["order_number"] == "0"
            and data["payment_result"] is None,
            "Not a fresh preview",
        )
    return cart, {
        "start": start,
        "finish": finish,
        "route": route,
        "bill": bill,
        "audit": audit,
        "proof": data.get("extensions", {}).get("ow_desk"),
        "preview": [
            data[k]
            for k in (
                "order_id",
                "status",
                "order_key",
                "order_number",
                "payment_result",
            )
        ]
        if route == "checkout"
        else None,
    }
