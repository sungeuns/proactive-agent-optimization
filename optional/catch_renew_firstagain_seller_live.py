"""Local Store API field test, inside one bwrap namespace."""

import json
import socket
import tempfile
from pathlib import Path
from unittest.mock import patch

from .woo import runtime

PLUGIN = runtime.ROOT / "woocommerce/offerwatch-firstagain/offerwatch-firstagain.php"
HERE = Path(__file__).resolve().parent

HOOK = """
if ($role==='firstinbox') {
    $_SERVER['REQUEST_URI']='/wp-json/wc/store/v1/cart';
    define('OW_FIRSTAGAIN_LAB',true);
    $GLOBALS['wp_filter']['muplugins_loaded'][1][]=[
        'function'=>static function(){ require __DIR__.'/again.php'; },
        'accepted_args'=>0
    ];
}
"""

ACTIONS = """
if ($op==='confirm') {
    $id=get_option('ow_ib_ids')[$input['slot']];
    $until=time()+$input['ttl'];
    $batch=[];
    for ($i=0;$i<$input['count'];$i++) {
        $batch[]=ow_firstagain_publish($id,$until);
    }
    ow_reply([$until,$batch]);
}
if ($op==='change') {
    $id=get_option('ow_ib_ids')[0];
    $p=wc_get_product($id);
    $p->set_sale_price((string)$input['price']);
    $p->set_price((string)$input['price']);
    ib_ok($p->save()===$id);
    ib_shipping($input['minimum'],$input['fee']);
    ow_reply([(int)wc_get_product($id)->get_price()]);
}
"""


def prepare(path):
    boot = (runtime.HERE / "bootstrap.php").read_text()
    setup = "require ABSPATH.'wp-settings.php';"
    first = "if ($role==='discovery') {"
    if boot.count(setup) != 1 or boot.count(first) != 1:
        raise ValueError("Unexpected bootstrap")
    source = (HERE / "catch_renew_firstinbox_store.php").read_text()
    for a, b in [
        ("$op=$input['op'];", "$op=$input['op'];" + ACTIONS),
        (
            "$t=$cart['totals'];",
            "$t=$cart['totals']; $extension=$cart['extensions']['offerwatch-firstagain']??null;",
        ),
        ("$codes,$bytes,$out];", "$codes,$bytes,$out,$extension];"),
    ]:
        if source.count(a) != 1:
            raise ValueError(a)
        source = source.replace(a, b)
    (path / "bootstrap.php").write_text(
        boot.replace(setup, HOOK + setup).replace(
            first, "if ($role==='firstinbox') require __DIR__.'/store.php';\n" + first
        )
    )
    (path / "store.php").write_text(source)
    (path / "again.php").write_bytes(PLUGIN.read_bytes())


def series(ask):
    def op(command, **kw):
        return ask("firstinbox", op=command, **kw)

    def confirm(*, slot=0, ttl=600, count=1):
        return op("confirm", slot=slot, ttl=ttl, count=count)

    def fetch():
        return op("return", slot=0)

    def change(price, fee, minimum=110000):
        return op("change", price=price, fee=fee, minimum=minimum)

    data = {"versions": ask("versions"), "seed": op("seed", prices=[95000, 95000])}
    data["initial"] = change(95000, 5000)
    data["before"] = op("prime", slot=0)
    data["one"] = confirm()
    data["opened"] = fetch()
    data["same"] = fetch()
    data["other"] = op("fresh", slot=1)
    data["coupon"] = op("fresh", slot=10)
    data["wrongSku"] = confirm(slot=1)
    data["expired"] = confirm(ttl=0)
    data["interimPrice"] = change(98000, 5000)
    data["interim"] = fetch()
    data["combined"] = change(98000, 2000)
    data["second"] = confirm()
    data["after"] = fetch()
    data["edge"] = change(98000, 2001)
    data["third"] = confirm()
    data["outside"] = fetch()
    data["back"] = change(98000, 2000)
    data["burst"] = confirm(count=11)
    data["returned"] = fetch()
    data["changedRules"] = change(98000, 2000, 109000)
    data["ruleDenied"] = confirm()
    data["unsupported"] = fetch()
    data["orders"] = op("end")
    return data


def measure():
    if socket.if_nameindex() != [(1, "lo")] or Path.cwd() != Path("/lab"):
        raise RuntimeError("Use the seller lab launcher")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)
        prepare(path)
        with (
            patch.object(runtime, "HERE", path),
            runtime.store("Asia/Seoul", bytecode=True) as ask,
        ):
            return series(ask)


if __name__ == "__main__":
    print(json.dumps(measure(), indent=2))
