"""Synthetic session fee stress after the initial stateless Woo cart experiment."""

import json
import os
import socket
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_finishline_native_live as native
from . import catch_renew_shelfstart_woo_live as shop
from .woo import runtime

HOOK = """
if ($role==='shelf' && $input['op']==='native') {
    $rule=$input['rule'];
    add_action('woocommerce_cart_calculate_fees',static function($cart) use($rule){
        $items=$cart->get_cart();
        if (!$items) return;
        shelf_need(count($items)===1 && WC()->session);
        $data=reset($items);
        $seen=WC()->session->get('ow_fee_seen',[]);
        $sku=$data['data']->get_sku();
        $seen[$sku]=true;
        WC()->session->set('ow_fee_seen',$seen);
        if ($rule==='control') return;
        [$direction,$n]=explode('-',$rule);
        $first=count($seen)<=(int)$n;
        if ($first===($direction==='first')) $cart->add_fee('Session packing',1,false);
    });
}
"""
RULES = ["control", "after-1", "first-1", "after-4", "first-4"]
ARMS = ["two", "reset", "split", "loop"]


def trial(ask):
    state = {"versions": ask("versions"), "ids": ask("shelf", op="setup")}
    state["state"] = ask(
        "shelf",
        op="change",
        prices=dict.fromkeys(shop.SKUS, 96000),
        rates={"04524": 4000, "63122": 4001},
        out=None,
        reserve=None,
        extra="",
    )
    state["public"] = ask("shelf", op="public")
    state["scenes"] = []
    with ThreadPoolExecutor(max_workers=2) as pool:
        for idx, rule in enumerate(RULES):

            def scoped(role, rule=rule, **kwargs):
                return ask(role, rule=rule, **kwargs)

            for order in (1, -1):
                arms = ARMS[idx % 4 :] + ARMS[: idx % 4]
                results = [
                    native.capture(scoped, a, "04524", shop.SKUS[::order], pool)
                    for a in arms[::order]
                ]
                state["scenes"].append({"rule": rule, "order": order, "arms": results})
    state["end"] = ask("shelf", op="close")
    return state


def run():
    shop.need(
        socket.if_nameindex() == [(1, "lo")] and native.HERE == Path("/lab/optional")
    )
    os.umask(0o077)
    root = runtime.HERE
    bootstrap = (root / "bootstrap.php").read_text()
    shelf = native.SHELF.read_text()
    tag = "if ($role==='store_return')"
    op = "if ($input['op']==='close')"
    shop.need(bootstrap.count(tag) == shelf.count(op) == 1)
    with tempfile.TemporaryDirectory() as tmp, patch.object(runtime, "HERE", Path(tmp)):
        (runtime.HERE / "bootstrap.php").write_text(
            bootstrap.replace(tag, HOOK + shop.HOOK + tag)
        )
        (runtime.HERE / "patch.php").write_bytes((root / "patch.php").read_bytes())
        (runtime.HERE / "shelf.php").write_text(
            shelf.replace(
                op, "if ($input['op']==='native') require __DIR__.'/native.php';\n" + op
            )
        )
        (runtime.HERE / "native.php").write_bytes(native.SOURCE.read_bytes())
        with runtime.store(zone="Asia/Seoul", bytecode=True) as ask:
            doc = trial(ask)
    print(json.dumps(doc, separators=(",", ":")))


if __name__ == "__main__":
    shop.need(sys.argv[1:] == ["--run"])
    run()
