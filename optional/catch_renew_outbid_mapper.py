"""Offline check of the Korean shipping settings projection against two WooCommerce carts."""

import argparse
import json
import shutil
import socket
import subprocess
import sys
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

from .woo import feed_export as f
from .woo import runtime as rt

ROOT = rt.ROOT
OUT = ROOT / "results/measured/catch-renew-outbid-mapper.json"
PIN = "db1436edb2794d71ea68a6983a659100a3fd068c68453496e736b1cebab597c0"
POSTCODES = ("04524", "63122")
NATIONAL = (0, 999, 1000, 1200, 4000, 4001, 13000)
REGIONAL = (
    (50, 700),
    (700, 50),
    (4000, 4001),
    (4001, 4000),
    (4000, 13000),
    (13000, 4000),
)
FILES = (
    "optional/woo/patch.php",
    "optional/woo/runtime.py",
    "optional/woo/feed_export.py",
    "optional/woo/bootstrap.php",
    "optional/catch_renew_shelfstart_woo.php",
    "optional/catch_renew_rival.php",
)
EXTRA = r"""
if ($input['op']==='map') {
    require_once __DIR__.'/google-listings-and-ads/vendor/autoload.php';
    $p = new \Automattic\WooCommerce\GoogleListingsAndAds\Proxies\WC();
    $g = new \Automattic\WooCommerce\GoogleListingsAndAds\Google\GoogleHelper($p);
    $m = new \Automattic\WooCommerce\GoogleListingsAndAds\Shipping\ShippingZone(
        $p, new \Automattic\WooCommerce\GoogleListingsAndAds\Shipping\ZoneLocationsParser($g),
        new \Automattic\WooCommerce\GoogleListingsAndAds\Shipping\ZoneMethodsParser($p),
        new \Automattic\WooCommerce\GoogleListingsAndAds\Shipping\LocationRatesProcessor());
    $rows = $m->get_shipping_rates_for_country('KR');
    $adapter = new \Automattic\WooCommerce\GoogleListingsAndAds\Shipping\GoogleAdapter\WCShippingSettingsAdapter([
        'currency'=>'KRW', 'delivery_times'=>['KR'=>['time'=>1,'max_time'=>2]],
        'rates_collections'=>[new \Automattic\WooCommerce\GoogleListingsAndAds\Shipping\CountryRatesCollection('KR',$rows)]
    ]);
    $services = $adapter->get_services();
    shelf_need(count($rows)===1 && count($services)===1 && $services[0]['deliveryCountries']===['KR']);
    $money = $services[0]['rateGroups'][0]['singleValue']['flatRate'];
    shelf_need($money['currencyCode']==='KRW' && $money['amountMicros']==$rows[0]->get_shipping_rate()->get_rate()*1000000);
    ow_reply([(string)$rows[0]->get_location(),$money['amountMicros']]);
}
"""


def need(value):
    if not value:
        raise ValueError("Inconsistent merchant shipping evidence")


def trials():
    return {"national": [(x, x) for x in NATIONAL], "postcodes": list(REGIONAL)}


def sources():
    return (
        {k: sha256((ROOT / k).read_bytes()).hexdigest() for k in FILES}
        | rt.PACKAGES
        | {f.PLUGIN.name: f.SHA256, "localMapper": sha256(EXTRA.encode()).hexdigest()}
    )


def replace(src, old, new):
    need(src.count(old) == 1)
    return src.replace(old, new)


def inspect(run, a, b):
    run(
        "shelf",
        op="change",
        prices={"OW-" + k: 96000 for k in "ABCDEFGH"},
        rates=dict(zip(POSTCODES, (a, b), strict=True)),
        out="",
        reserve="",
    )
    pair = [run("shelf", op="cart", sku="OW-A", zone=pc) for pc in POSTCODES]
    view = run(
        "shelf", op="rival", sku="OW-A", price=96000, until=2145916800, view=True
    )
    (offer,) = view["offer"]["offers"]
    need(offer["priceCurrency"] == "KRW" and int(offer["price"]) == 96000)
    need("Current price is: &#8361;96,000." in view["html"])
    location, micros = run("shelf", op="map")
    return {
        "configured": [a, b],
        "carts": [
            {key: x[key] for key in ("unit", "shipping", "total", "status", "fee")}
            for x in pair
        ],
        "html": sha256(view["html"].encode()).hexdigest(),
        "shippingDetails": offer["shippingDetails"],
        "location": location,
        "flatRateMicros": micros,
    }


def measure():
    need(
        Path.cwd() == Path("/lab")
        and socket.if_nameindex() == [(1, "lo")]
        and not Path("/home").exists()
    )
    root = rt.HERE
    data = {"sources": sources(), "shops": {}}
    with TemporaryDirectory() as tmp, patch.object(rt, "HERE", Path(tmp)):
        need(sha256(f.PLUGIN.read_bytes()).hexdigest() == f.SHA256)
        with ZipFile(f.PLUGIN) as z:
            z.extractall(tmp)
        route = "if ($role==='shelf') require __DIR__.'/shelf.php';\n"
        marker = "if ($role==='store_return')"
        (rt.HERE / "bootstrap.php").write_text(
            replace((root / "bootstrap.php").read_text(), marker, route + marker)
        )
        (rt.HERE / "patch.php").write_bytes((root / "patch.php").read_bytes())
        marker = "if ($input['op']==='close')"
        src = (root.parent / "catch_renew_shelfstart_woo.php").read_text()
        extra = (
            (root.parent / "catch_renew_rival.php").read_text().removeprefix("<?php")
        )
        allowed = sorted({x for rows in trials().values() for row in rows for x in row})
        src = replace(src, "[4000,4001]", json.dumps(allowed))
        for label, pairs in trials().items():
            php = replace(src, marker, EXTRA + extra + marker)
            if label == "national":
                php = replace(
                    php,
                    "foreach (['04524','63122'] as $zip)",
                    "foreach (['04524'] as $zip)",
                )
                php = replace(php, "$zone->add_location($zip,'postcode');", "")
            (rt.HERE / "shelf.php").write_text(php)
            with rt.store() as run:
                versions = run("versions")
                run("shelf", op="setup")
                data["shops"][label] = {
                    "versions": {
                        k: versions[k] for k in ("wordpress", "woocommerce", "php")
                    },
                    "rows": [inspect(run, a, b) for a, b in pairs],
                    "end": run("shelf", op="close"),
                }
    return data


def replay():
    bwrap = shutil.which("bwrap")
    need(bwrap)
    cmd = [
        bwrap,
        "--die-with-parent",
        "--new-session",
        "--unshare-net",
        "--unshare-pid",
        "--unshare-ipc",
        "--clearenv",
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--tmpfs",
        "/tmp",
        "--symlink",
        "usr/lib",
        "/lib",
        "--symlink",
        "usr/lib64",
        "/lib64",
        "--symlink",
        "usr/bin",
        "/bin",
    ]
    for src in (
        Path("/usr"),
        Path("/etc"),
        ROOT / "optional",
        ROOT / "tools",
        rt.LAB,
        f.PLUGIN,
    ):
        need(src.resolve(strict=True) == src)
        dst = Path("/lab") / src.relative_to(ROOT) if src.is_relative_to(ROOT) else src
        cmd += ["--ro-bind", src, dst]
    cmd += [
        "--chdir",
        "/lab",
        "--setenv",
        "HOME",
        "/tmp",
        "--setenv",
        "LANG",
        "C.UTF-8",
        "--setenv",
        "PATH",
        "/usr/bin",
        "--",
        "/usr/bin/python3",
        "-B",
        "-S",
        "-m",
        "optional.catch_renew_outbid_mapper",
        "--inside",
    ]
    return json.loads(
        subprocess.check_output(cmd, env={}, stdin=subprocess.DEVNULL, timeout=240)
    )


def validate(data):
    need(data["sources"] == sources() and set(data["shops"]) == set(trials()))
    html = set()
    matches = 0
    for label, pairs in trials().items():
        shop = data["shops"][label]
        need(
            shop["end"] == [0, 0, 0]
            and shop["versions"]["wordpress"] == "7.2"
            and shop["versions"]["woocommerce"] == "11.4.1"
        )
        region = {"@type": "DefinedRegion", "addressCountry": "KR"}
        areas = (
            [region]
            if label == "national"
            else [region | {"postalCode": [k]} for k in POSTCODES]
        )
        for row, pair in zip(shop["rows"], pairs, strict=True):
            need(row["configured"] == list(pair) and row["location"] == "KR")
            need(
                row["shippingDetails"]
                == [
                    {"@type": "OfferShippingDetails", "shippingDestination": [x]}
                    for x in areas
                ]
            )
            html.add(row["html"])
            mapped = int(format(pair[-1], ",").split(",")[0])
            need(row["flatRateMicros"] == str(mapped * 1000000))
            for cart, amount in zip(row["carts"], pair, strict=True):
                need(
                    cart
                    == {
                        "status": 201,
                        "unit": 96000,
                        "fee": 0,
                        "shipping": amount,
                        "total": 96000 + amount,
                    }
                )
                matches += mapped == amount
    need(len(html) == 1 and len(next(iter(html))) == 64)
    return matches


def read():
    raw = OUT.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    data = json.loads(raw)
    validate(data)
    return data


def main():
    if sys.argv[1:] == ["--inside"]:
        print(json.dumps(measure()))
        return
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    data = read()
    if args.replay:
        need(data == replay())
    print("13 shipping settings, 26 carts, matching amounts", validate(data))


if __name__ == "__main__":
    main()
