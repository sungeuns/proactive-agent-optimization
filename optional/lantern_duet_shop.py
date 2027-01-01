"""Two-SKU batches in the existing private loopback lab only."""

import shutil

from .lantern_tide_run import lab, millis, require, shop, x

PHP = "optional/lantern_duet.php"


def router(dest, source):
    route = x.router(dest, source)
    shutil.copyfile(
        lab.ROOT / PHP, dest / "wordpress/wp-content/mu-plugins/lantern_duet.php"
    )
    # Allow exactly one or two add-item steps, between update and apply.
    body = route.read_text()
    anchor = (
        "    if (array_map('ow_projection_path',array_column($body['requests'],'path'))"
    )
    verbs = "array_column($body['requests'],'method') !== ['POST','POST','POST']"
    require(body.count(anchor) == body.count(verbs) == 1, "Unexpected lab router")
    route.write_text(
        body.replace(
            anchor,
            "    if (count($body['requests'])===4) array_splice($writes,2,0,['cart/add-item']);\n"
            + anchor,
        ).replace(
            verbs,
            "array_column($body['requests'],'method') !== array_fill(0,count($writes),'POST')",
        )
    )
    return route


def issue(ask, client, op, **kw):
    ask("versions", duet={"op": op, **kw})
    return shop.store.read(client.metrics.with_name("duet.json"))


def batch(client, seen, lines, code):
    start = millis()
    api = lab.h.lab
    empty, headers, first = client.send("GET", api.PREFIX + "cart", {})
    key = headers["Cart-Token"]
    require(
        key
        and key not in seen
        and headers["Nonce"]
        and empty["items"] == empty["coupons"] == [],
        "Not a new guest",
    )
    seen.add(key)
    address = api.address("KR")
    stages = [
        (
            "cart/update-customer",
            {"shipping_address": address, "billing_address": address},
        ),
        *(("cart/add-item", {"id": pid, "quantity": n}) for pid, _, n in lines),
        ("cart/apply-coupon", {"code": code.lower()}),
    ]
    body = {
        "requests": [
            {
                "method": "POST",
                "path": api.PREFIX + p,
                "headers": {"Nonce": headers["Nonce"]},
                "body": v,
            }
            for p, v in stages
        ],
        "validation": "normal",
    }
    data, _, cost = client.send("POST", api.PREFIX + "batch", headers, body)
    rows = data["responses"]
    status = [v["status"] for v in rows]
    require(
        status[:-1] == [200] + [201] * len(lines) and status[-1] in (200, 400),
        "Batch shape",
    )
    before = rows[-2]["body"]
    final = rows[-1]["body"]
    failure = None
    if status[-1] == 400:
        failure = final["code"]
        final = None
    return (
        before,
        final,
        {
            "start": start,
            "finish": millis(),
            "code": code,
            "http": status,
            "wire": first["wire"] + cost["wire"],
            "error": failure,
        },
    )
