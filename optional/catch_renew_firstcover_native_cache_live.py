"""Matched terminal deadline. Count filter invocations inside native WooCommerce."""

import json
import socket
import tempfile
import time
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_firstcover_native_trial as base

need, now, live = base.need, base.now, base.live
runtime = live.runtime
ROOT = runtime.ROOT
PLAN = ROOT / "research/catch-renew-firstcover-native-cache-plan.ko.md"
RUNNER = live.HERE / "catch_renew_firstcover_native_cache_run.sh"
MODES = ("refresh", "default", "terms")
REPEATS = 16
CHECKS = (
    ("raised", 5000, True),
    ("tooMuch", 5001, True),
    ("back", 5000, True),
    ("out", 5000, False),
    ("in", 5000, True),
)

EXTRA = """
$GLOBALS['fc_calls']=0;
add_filter('woocommerce_package_rates', static function ($rates) {
    ++$GLOBALS['fc_calls'];
    return $rates;
}, 1);
if (($input['mode']??'')==='terms') {
    add_filter('woocommerce_cart_shipping_packages', static function ($packages) {
        [$flat,$free]=get_option('ow_ib_methods');
        $grant=get_option(fc_name());
        $terms=[
            fc_active($grant,fc_now()), $grant,
            get_option("woocommerce_flat_rate_{$flat}_settings"),
            get_option("woocommerce_free_shipping_{$free}_settings"),
            get_woocommerce_currency(),wc_tax_enabled(),!empty(WC()->cart->get_fees()),
            count(WC()->cart->get_cart()),
        ];
        foreach ($packages as &$package) {
            $status=[];
            foreach ($package['contents'] as $row) {
                $sku=$row['data']->get_sku();
                $price=(int)$row['data']->get_price();
                $status[]=[$row['product_id'],$row['quantity'],$price,
                    fc_product($row['product_id'],$sku,$price,$row['quantity'],false)];
            }
            $package['firstcover_check']=hash('sha256',wp_json_encode([$terms,$status]));
        }
        return $packages;
    });
}
"""


def sources():
    files = [
        Path(__file__),
        RUNNER,
        PLAN,
        Path(base.__file__),
        Path(live.__file__),
        live.HOOK,
        Path(live.previous.__file__),
        Path(live.previous.previous.__file__),
        live.HERE / "catch_renew_firstinbox_store.php",
        Path(runtime.__file__),
        live.HERE / "woo/bootstrap.php",
    ]
    return {
        str(p.resolve().relative_to(ROOT)): sha256(p.read_bytes()).hexdigest()
        for p in files
    }


def prepare(folder):
    live.prepare(folder)
    for name, old, new in [
        (
            "store.php",
            "require __DIR__.'/firstcover.php';",
            "require __DIR__.'/firstcover.php';" + EXTRA,
        ),
        (
            "firstcover.php",
            "ow_reply($period + compact",
            "ow_reply(['calculations'=>$GLOBALS['fc_calls']] + $period + compact",
        ),
    ]:
        path = folder / name
        src = path.read_text()
        need(src.count(old) == 1)
        path.write_text(src.replace(old, new))


def run(zone, ask):
    def api(op, **args):
        return ask("firstinbox", op=op, **args)

    def commit(fee=5000, stock=True):
        return api(
            "commit", prices=base.PRICES, fee=fee, stock=[stock, True, True], ttl=180
        )

    order = MODES if zone == "UTC" else MODES[::-1]

    def read(label, force=False):
        results = {}
        for mode in order:
            fresh = force or mode == "refresh"
            start = now()
            record = api(
                "covered",
                key=MODES.index(mode),
                mode="refresh" if fresh else mode,
                keep_cache=not fresh,
            )
            results[mode] = [start, now(), record]
        rows.append([label, results])

    ids = api("seed", prices=base.PRICES)["ids"]
    begin = commit()
    carts = [api("basket", key=i, slots=[0, 1]) for i in range(3)]
    stop = now() + 22500
    grants = [api("cover", key=i, ttl_ms=60000, deadline_ms=stop) for i in range(3)]
    rows = []
    steps = []
    for label, fee, stock in CHECKS:
        steps.append([commit(fee, stock), api("rates", fee=fee, threshold=110001)])
        read(label)
    for i in range(REPEATS):
        read("fixed" + str(i + 1))
    need(now() < stop)
    time.sleep(max(0, stop + 30 - now()) / 1000)
    read("expired")
    read("expiredAgain")
    read("force", True)
    return {
        "version": ask("versions"),
        "ids": ids,
        "initial": begin,
        "prime": carts,
        "deadline": stop,
        "grants": grants,
        "steps": steps,
        "events": rows,
        "orders": api("end"),
    }


def shop(zone):
    need(Path.cwd() == Path("/lab") and socket.if_nameindex() == [(1, "lo")])
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        prepare(folder)
        with (
            patch.object(runtime, "HERE", folder),
            runtime.store(zone, bytecode=True) as ask,
        ):
            return run(zone, ask)


if __name__ == "__main__":
    data = {"sources": sources(), "stores": [shop(tz) for tz in base.ZONES]}
    need(sources() == data["sources"])
    print(json.dumps(data, indent=2))
