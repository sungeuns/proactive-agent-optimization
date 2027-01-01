"""Observe four stock paths, including a real one-minute WooCommerce expiry per shop."""

import json
import os
import socket
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from .catch_renew_shelfstart_woo_live import (
    CATALOG,
    HERE,
    HOOK,
    OUT,
    SKUS,
    need,
    runtime,
    sha,
)

# Executed only after the base script's disposable-shop guard and never on a live store.
OBSERVE = """
if ($input['op']==='hold') {
    global $wpdb;
    switch ($input['action']) {
        case 'expire':
        case 'reserve':
            $minutes=$input['action']==='expire'?1:30;
            update_option('woocommerce_hold_stock_minutes',(string)$minutes);
            wc_reserve_stock_for_order(wc_get_order(get_option('shelf_drafts')['OW-C']));
            break;
        case 'release': shelf_release(); break;
        case 'read': break;
        default: shelf_need(false);
    }
    $now=(int)$wpdb->get_var("SELECT UNIX_TIMESTAMP()");
    $expiry=(int)$wpdb->get_var("SELECT UNIX_TIMESTAMP(expires) FROM {$wpdb->wc_reserved_stock}");
    ow_reply(['at'=>shelf_now(),'action'=>$input['action'],'db'=>$now,'expiry'=>$expiry,'counts'=>shelf_counts()]);
}
"""
ACTIONS = {
    "held_held": ["reserve", "read", "read"],
    "held_free": ["expire", "read", "read"],
    "free_held": ["reserve", "release", "reserve"],
    "free_free": ["reserve", "release", "read"],
}


def observe(ask, action):
    state = ask("shelf", op="hold", action=action)
    export = ask("shelf", op="export")
    raw = export.pop("csv").encode()
    need(sha(raw) == export["sha256"] and len(raw) == export["bytes"])
    public = ask("shelf", op="public")
    cart = ask("shelf", op="cart", zone="04524", sku="OW-C")
    return {"state": state, "export": export, "public": public, "cart": cart}


def change(ask, idx):
    ask(
        "shelf",
        op="change",
        prices=dict(zip(SKUS, CATALOG[idx], strict=True)),
        rates={"04524": 4000, "63122": 4000 + int(idx == 1)},
        out="OW-H" if idx == 1 else None,
        reserve=None,
        extra="",
    )


def trial(ask, rep):
    data = {"versions": ask("versions"), "ids": ask("shelf", op="setup"), "paths": {}}
    for name, actions in list(ACTIONS.items())[:: -1 if rep else 1]:
        change(ask, 0)
        rows = [observe(ask, "read")]
        change(ask, 1)
        for pos, action in enumerate(actions):
            if name == "held_free" and pos == 2:
                state = rows[-1]["state"]
                remaining = state["expiry"] - state["db"]
                need(0 < remaining <= 60)
                print("Waiting for natural expiry", remaining, flush=True)
                time.sleep(remaining + 1)
            rows.append(observe(ask, action))
        change(ask, 2)
        rows.append(observe(ask, "read"))
        data["paths"][name] = rows
        print(rep, name, [r["cart"]["status"] for r in rows], flush=True)
    data["end"] = ask("shelf", op="close")
    return data


def run():
    need(socket.if_nameindex() == [(1, "lo")] and str(HERE) == "/lab/optional")
    need(OUT.is_dir() and not list(OUT.iterdir()))
    os.umask(0o077)
    root = runtime.HERE
    src = (root / "bootstrap.php").read_text()
    tag = "if ($role==='store_return')"
    php = (HERE / "catch_renew_shelfstart_woo.php").read_text()
    marker = "if ($input['op']==='close')"
    need(src.count(tag) == php.count(marker) == 1)
    doc = {
        "php": sha(php.encode()),
        "bootstrap": sha(src.encode()),
        "observe": sha(OBSERVE.encode()),
        "runs": [],
    }
    with tempfile.TemporaryDirectory() as tmp, patch.object(runtime, "HERE", Path(tmp)):
        (runtime.HERE / "bootstrap.php").write_text(src.replace(tag, HOOK + tag))
        (runtime.HERE / "shelf.php").write_text(php.replace(marker, OBSERVE + marker))
        (runtime.HERE / "patch.php").write_bytes((root / "patch.php").read_bytes())
        for rep in range(2):
            with runtime.store(zone="Asia/Seoul", bytecode=True) as ask:
                doc["runs"].append(trial(ask, rep))
            (OUT / f"through-{rep}.json").write_text(
                json.dumps(doc, separators=(",", ":")) + "\n"
            )
    print("Done", flush=True)


if __name__ == "__main__":
    need(len(sys.argv) == 1)
    run()
