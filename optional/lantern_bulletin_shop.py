"""Local coupon issuer and paired WooCommerce guest quotes."""

import shutil
import time
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from tools import lantern_bulletin as notice
from tools.lantern_cart import Watch, delivered

from . import lantern_cart_http as h
from .lantern_discovery import ROOT, read, sha

SKU = "BEAM-17"
TARGET = 94200
BASE = "examples/lantern/bulletins.json"
EXTRA = "examples/lantern/bulletin-extra.json"
PUBLISHER = "examples/lantern/bulletin.php"
PHP = "optional/lantern_bulletin.php"
original = h.router
require = h.require


def millis():
    return time.time_ns() // 1000000


def corpus():
    require(
        sha(BASE) == "e194968eb55e0f84a6ceedf41ba75471d8b7713dfe9bd873b50a86df1d815822",
        "Unexpected initial copy",
    )
    cases = read(BASE) + read(EXTRA)
    expected = [
        (f"{key}{i + 1:02d}", family)
        for key, family, n in (
            ("p", "plain", 6),
            ("l", "layout", 6),
            ("c", "clutter", 6),
            ("h", "extra", 16),
        )
        for i in range(n)
    ]
    require([(c["id"], c["family"]) for c in cases] == expected, "Unpaired copy")
    for case in cases:
        html = case["html"]
        require(
            html.count("{sku}") == html.count("{end}") == html.count("{code}") == 1
            and html.count("{other}") == int(case["family"] in ("clutter", "extra")),
            "Missing placeholder",
        )
    return cases


def router(dest, source):
    result = original(dest, source)
    plugins = dest / "wordpress/wp-content/mu-plugins"
    for name in (PUBLISHER, PHP):
        shutil.copyfile(ROOT / name, plugins / Path(name).name)
    return result


@contextmanager
def shop():
    with patch.object(h, "router", router), h.local() as (ask, versions, client):
        # One independent warmup of the public Store API without a trial code.
        _, status, _ = client.fresh("KR")
        require(status == [200, 201, 200], "No initial cart")
        yield ask, versions, client


def issue(ask, client, case, kind, near):
    ask(
        "versions",
        bulletin={
            "id": client.pid,
            "template": case["html"],
            "deny": kind == "denied",
            "life": 3 if near or kind == "expired" else 12,
        },
    )
    publication = read(client.metrics.with_name("published.json"))
    require(
        set(publication) == {"body", "issued", "code", "other", "end"},
        "Unexpected fixture",
    )
    return publication


def quote(client, code, grant, end):
    require(notice.CODE.fullmatch(code), "Expected synthetic coupon")
    start = millis()
    require(
        grant["start"] <= start < grant["until"] and start < end * 1000, "Closed grant"
    )
    zone = grant["zone"]
    address = h.lab.address(zone)
    w = Watch(
        client.pid,
        SKU,
        code.lower(),
        zone,
        address["state"],
        address["postcode"],
        TARGET,
        grant["start"] // 1000,
        end,
    )
    send = client.send

    def bound(verb, path, headers, body=None):
        if path == h.lab.PREFIX + "batch":
            entry = body["requests"][-1]
            require(
                entry["path"] == h.lab.PREFIX + "cart/apply-coupon"
                and entry["body"] == {"code": "save10"},
                "Unexpected batch",
            )
            entry["body"] = {"code": w.coupon}
        return send(verb, path, headers, body)

    with patch.object(client, "send", bound):
        cart, status, bills = client.fresh(zone)
    amount = delivered(w, cart) if cart else None
    require(status in ([200, 201, 200], [200, 201, 400]), "Unexpected refusal")
    return {
        "start": start,
        "finish": millis(),
        "total": amount,
        "http": status,
        "wire": sum(b["wire"] for b in bills),
    }
