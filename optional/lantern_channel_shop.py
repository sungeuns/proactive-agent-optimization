"""Native Store API collection queries in the same private, synthetic coupon lab."""

import shutil
from contextlib import contextmanager
from datetime import datetime, timezone
from unittest.mock import patch

from . import lantern_bulletin_shop as lab
from .lantern_bulletin_shop import millis, read, require

PHP = "optional/lantern_channel.php"
FIELDS = "id,sku,permalink,type,short_description,is_password_protected"
original = lab.router


def router(dest, source):
    route = original(dest, source)
    shutil.copyfile(
        lab.ROOT / PHP, dest / "wordpress/wp-content/mu-plugins/lantern_channel.php"
    )
    src = route.read_text()
    prior = "$uri = ow_projection_path($_SERVER['REQUEST_URI'] ?? '');"
    check = r"""
$collection = $_SERVER['REQUEST_METHOD']==='GET' && !isset($_SERVER['HTTP_COOKIE'])
    && !isset($_SERVER['HTTP_AUTHORIZATION']) && !isset($_SERVER['HTTP_CART_TOKEN'])
    && preg_match('~^/wp-json/wc/store/v1/products\?per_page=100&orderby=id&order=asc&_fields=FIELDS(?:&include=[1-9][0-9]{0,8}(?:,[1-9][0-9]{0,8}){0,99})?(?:&on_sale=true|&after=[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z&date_column=modified(?:_gmt)?)?$~D',$_SERVER['REQUEST_URI']);
$uri = $collection ? $prefix.'products' : ow_projection_path($_SERVER['REQUEST_URI'] ?? '');
""".replace("FIELDS", FIELDS)
    guard = "elseif (!in_array($path,['cart','batch'],true))"
    require(src.count(prior) == src.count(guard) == 1, "Unexpected route guards")
    src = src.replace(prior, check).replace(
        guard, "elseif ($collection) $allowed=['products']; " + guard
    )
    route.write_text(src)
    return route


@contextmanager
def shop(zone="Asia/Seoul", extras=0):
    with patch.object(lab, "router", router), lab.shop() as (ask, versions, client):
        versions = ask(
            "versions", channel={"id": client.pid, "zone": zone, "extras": extras}
        )
        ids = read(client.metrics.with_name("channel.json"))["ids"]
        require(len(ids) == 1 + extras and versions["timezone"] == zone, "Lab setup")
        yield ask, versions, client, ids


def publish(ask, client, case, kind="sale", life=12, form="marker"):
    ask(
        "versions",
        bulletin={
            "id": client.pid,
            "template": case["html"],
            "deny": kind == "denied",
            "life": life,
        },
        channel={"id": client.pid, "form": form},
    )
    return {
        **read(client.metrics.with_name("published.json")),
        **read(client.metrics.with_name("channel.json")),
    }


def path(ids=(), since=None, col="modified", sale=False):
    url = (
        lab.h.lab.PREFIX
        + "products?per_page=100&orderby=id&order=asc&_fields="
        + FIELDS
    )
    if ids:
        url += "&include=" + ",".join(map(str, ids))
    if sale:
        url += "&on_sale=true"
    if since is not None:
        stamp = datetime.fromtimestamp(since, timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )
        url += f"&after={stamp}&date_column={col}"
    return url


def fetch(client, url):
    start = millis()
    data, _, bill = client.send("GET", url, {})
    require(
        type(data) is list and bill["http"] == 200 and bill["sessions"] == 0,
        "Unexpected public read",
    )
    return data, {
        "start": start,
        "finish": millis(),
        "wire": bill["wire"],
        "cpu": bill["cpu"],
        "us": bill["us"],
        "n": len(data),
    }
