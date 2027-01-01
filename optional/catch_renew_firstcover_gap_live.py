"""Native before/after coupon shipping rules and the same cart across processes."""

import itertools
import json
import socket
import tempfile
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_firstcover_gap as gap

from . import catch_renew_firstbasket_native_live as shop

runtime, need = shop.runtime, gap.need
ROOT = runtime.ROOT
PARAMS = list(
    itertools.product(
        [False, True], [110000, 110001], [3000, 5000], [-1, 0, 1, 1500, 5000, 5001]
    )
)
EXT = """
if ($op==='terms') {
    [$flat,$free]=get_option('ow_ib_methods');
    $key="woocommerce_free_shipping_{$free}_settings";
    $amount=$input['amount'];
    ib_ok(is_int($amount) && $amount>=0 && $amount<=5000 && is_bool($input['before']));
    $c=new WC_Coupon('lab3000');
    if ($amount) {
        $c->set_amount($amount);
        ib_ok($c->save());
    }
    $opt=get_option($key);
    $opt['min_amount']=(string)$input['threshold'];
    $opt['ignore_discounts']=$input['before']?'yes':'no';
    update_option($key,$opt);
    WC_Cache_Helper::get_transient_version('shipping',true);
    $settings=get_option($key);
    $test=new WC_Coupon('lab3000');
    ib_ok($test->get_discount_type()==='fixed_cart');
    ow_reply([(int)$settings['min_amount'],$settings['ignore_discounts']==='yes',
        (int)get_option("woocommerce_flat_rate_{$flat}_settings")['cost'],$amount?(int)$test->get_amount():0]);
}
"""


def fingerprint():
    files = [
        Path(__file__),
        Path(gap.__file__),
        Path(shop.__file__),
        Path(shop.previous.__file__),
        Path(runtime.__file__),
        ROOT / "optional/woo/bootstrap.php",
        ROOT / "optional/catch_renew_firstinbox_store.php",
        ROOT / "optional/catch_renew_firstcover_gap_run.sh",
        ROOT / "research/catch-renew-firstcover-gap-plan.ko.md",
    ]
    return {str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest() for p in files}


def prepare(folder):
    shop.prepare(folder)
    p = folder / "store.php"
    s = p.read_text()
    marker = "$op=$input['op'];"
    need(s.count(marker) == 1)
    p.write_text(s.replace(marker, marker + EXT))


def experiment(ask, zone):
    def api(op, **kw):
        return ask("firstinbox", op=op, **kw)

    ids = api("seed", prices=[60000, 50000])["ids"]
    records = []
    serial = 0
    for before, threshold, fee, delta in PARAMS if zone == "UTC" else PARAMS[::-1]:
        stamp = api(
            "commit", prices=[60000 + delta, 50000], stock=[True] * 2, fee=fee, ttl=600
        )
        arms = gap.compare(110000 + delta, threshold, fee, before)
        amounts = sorted({x["coupon"] for x in arms.values()}, reverse=zone != "UTC")
        checks = []
        for amt in amounts:
            serial += 1
            terms = api("terms", amount=amt, before=before, threshold=threshold)
            new = api("basket", key=serial, slots=[0, 1], coupon=bool(amt))
            ret = api("basket", key=serial, slots=[])
            checks.append([terms, new, ret])
        records.append([before, threshold, fee, delta, stamp, checks])
    return {
        "zone": zone,
        "versions": ask("versions"),
        "ids": ids,
        "records": records,
        "orders": api("end")[0],
    }


def study(zone):
    need(socket.if_nameindex() == [(1, "lo")] and Path.cwd() == Path("/lab"))
    with tempfile.TemporaryDirectory() as t:
        root = Path(t)
        prepare(root)
        with (
            patch.object(runtime, "HERE", root),
            runtime.store(zone, bytecode=True) as ask,
        ):
            return experiment(ask, zone)


if __name__ == "__main__":
    print(json.dumps([study(tz) for tz in ("UTC", "Asia/Seoul")], indent=2))
