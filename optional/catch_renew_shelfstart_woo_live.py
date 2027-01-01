"""Run the native WooCommerce CSV evidence trial, inside the supplied offline wrapper."""

import hashlib
import json
import os
import socket
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from .woo import runtime

HERE = Path(__file__).resolve().parent
OUT = Path("/out")
SKUS = tuple("OW-" + c for c in "ABCDEFGH")
ZONES = ("04524", "63122")
PHASES = ("before", "inside", "current")
CATALOG = (
    (95000, 96000, 95000, 95000, 97000, 95000, 95000, 96000),
    (97000, 96000, 97000, 97000, 95000, 95000, 97000, 97000),
    (96000, 96000, 96000, 96000, 96000, 95000, 96001, 96000),
)
HOOK = """
if ($role==='shelf') {
    if ($extra=get_option('shelf_extra')) {
        add_action('woocommerce_cart_calculate_fees',static function($cart) use($extra) {
            foreach($cart->get_cart() as $line) {
                if ($line['data']->get_sku()===$extra) $cart->add_fee('Synthetic packing',1,false);
            }
        });
    }
    require __DIR__.'/shelf.php';
    exit(1);
}
"""


def need(ok):
    if not ok:
        raise ValueError("Unexpected offline shop state")


def sha(b):
    return hashlib.sha256(b).hexdigest()


def trial(ask, rep):
    data = {"versions": ask("versions"), "ids": ask("shelf", op="setup"), "worlds": {}}
    print("Shop", rep, data, flush=True)
    with ThreadPoolExecutor(max_workers=4) as pool:
        for name in ("plain", "reserved", "fee")[:: -1 if rep else 1]:
            record = data["worlds"][name] = {}
            for idx, phase in enumerate(PHASES):
                state = ask(
                    "shelf",
                    op="change",
                    prices=dict(zip(SKUS, CATALOG[idx], strict=True)),
                    rates={"04524": 4000, "63122": 4000 + int(idx == 1)},
                    out="OW-H" if idx == 1 else None,
                    reserve=[None, "OW-C", "OW-D"][idx] if name == "reserved" else None,
                    extra=["", "OW-B", "OW-A"][idx] if name == "fee" else "",
                )
                export = ask("shelf", op="export")
                raw = export.pop("csv").encode()
                need(sha(raw) == export["sha256"] and len(raw) == export["bytes"])
                fp = OUT / (phase + ".csv")
                if fp.exists():
                    need(fp.read_bytes() == raw)
                else:
                    fp.write_bytes(raw)
                public = ask("shelf", op="public")
                checks = {
                    (zone, sku): pool.submit(
                        ask, "shelf", op="cart", zone=zone, sku=sku
                    )
                    for zone in ZONES
                    for sku in SKUS
                }
                carts = {
                    zone: {sku: checks[(zone, sku)].result() for sku in SKUS}
                    for zone in ZONES
                }
                record[phase] = {
                    "state": state,
                    "export": export,
                    "public": public,
                    "carts": carts,
                }
                print(
                    name,
                    phase,
                    export["bytes"],
                    [
                        [r.get("total", r.get("error")) for r in v.values()]
                        for v in carts.values()
                    ],
                    flush=True,
                )
    data["end"] = ask("shelf", op="close")
    return data


def run():
    need(socket.if_nameindex() == [(1, "lo")] and str(HERE) == "/lab/optional")
    need(OUT.is_dir() and not list(OUT.iterdir()))
    os.umask(0o077)
    root = runtime.HERE
    src = (root / "bootstrap.php").read_text()
    tag = "if ($role==='store_return')"
    need(src.count(tag) == 1)
    php = Path(__file__).with_name("catch_renew_shelfstart_woo.php")
    doc = {"php": sha(php.read_bytes()), "bootstrap": sha(src.encode()), "runs": []}
    with tempfile.TemporaryDirectory() as tmp, patch.object(runtime, "HERE", Path(tmp)):
        (runtime.HERE / "bootstrap.php").write_text(src.replace(tag, HOOK + tag))
        (runtime.HERE / "shelf.php").write_bytes(php.read_bytes())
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
