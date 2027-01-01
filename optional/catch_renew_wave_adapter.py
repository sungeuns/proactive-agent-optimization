"""Check saved-cart projection against actual guarded local Woo REST responses."""

import json
import os
import socket
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_wave as wave
from tools import offerwatch_renew_wave_woo as woo

from . import catch_renew_shelfstart_woo_live as shop
from . import catch_renew_wave_capture as capture
from .woo import runtime


def run():
    shop.need(
        socket.if_nameindex() == [(1, "lo")]
        and not Path("/home").exists()
        and shop.HERE == Path("/lab/optional")
    )
    os.umask(0o077)
    root = runtime.HERE
    tag = "if ($role==='store_return')"
    shelf = (shop.HERE / "catch_renew_shelfstart_woo.php").read_text()
    marker = (
        "return compact('status','started','finished','unit','shipping','fee','total');"
    )
    shop.need(shelf.count(marker) == 1)
    output = []
    with tempfile.TemporaryDirectory() as tmp, patch.object(runtime, "HERE", Path(tmp)):
        (runtime.HERE / "bootstrap.php").write_text(
            (root / "bootstrap.php").read_text().replace(tag, shop.HOOK + tag)
        )
        (runtime.HERE / "patch.php").write_bytes((root / "patch.php").read_bytes())
        (runtime.HERE / "shelf.php").write_text(shelf.replace(marker, "return $doc;"))
        with runtime.store(zone="Asia/Seoul", bytecode=True) as ask:
            versions = ask("versions")
            ask("shelf", op="setup")
            for fee in ("", "OW-B"):
                ask(
                    "shelf",
                    op="change",
                    prices=dict.fromkeys(shop.SKUS, 96000),
                    rates={"04524": 4000, "63122": 4001},
                    out=None,
                    reserve=None,
                    extra=fee,
                )
                for zone, rate in (("04524", 4000), ("63122", 4001)):
                    bodies = [
                        json.dumps(ask("shelf", op="cart", sku=k, zone=zone)).encode()
                        for k in shop.SKUS[:4]
                    ]
                    carts = woo.convert("demo", zone, "r1", bodies)
                    public = (
                        "shop,zone,revision,sku,unit,shipping,fee,stock,held\n"
                        + "".join(
                            f"demo,{zone},r1,{k},96000,{rate},0,1,0\n"
                            for k in shop.SKUS[:4]
                        )
                    )
                    result = wave.audit(wave.combine(public.encode(), carts))
                    output.append(
                        {
                            "zone": zone,
                            "extra": bool(fee),
                            "csv": carts.decode(),
                            "report": result,
                        }
                    )
            shop.need(ask("shelf", op="close") == [0, 0, 0])
    print(json.dumps({"versions": versions, "checks": output}))


def check(doc):
    from .catch_renew_crossing_woo import VERSIONS

    shop.need(doc["versions"] == VERSIONS)
    cases = [(z, flag) for flag in (False, True) for z in ("04524", "63122")]
    for record, (zone, active) in zip(doc["checks"], cases, strict=True):
        expected = "shop,zone,revision,sku,available,total\n" + "".join(
            f"demo,{zone},r1,{k},1,{100000 + int(zone == '63122') + int(active and k == 'OW-B')}\n"
            for k in shop.SKUS[:4]
        )
        report = {
            "count": 4,
            "stockErrors": 0,
            "priceErrors": int(active),
            "match": 4 - int(active),
            "blocked": active,
            "examples": ["OW-B"] if active else [],
        }
        shop.need(
            record == {"zone": zone, "extra": active, "csv": expected, "report": report}
        )


def main():
    if sys.argv[1:] == ["--isolated"]:
        run()
        return
    target = capture.ROOT / "results/measured/catch-renew-wave-adapter.json"
    check(json.loads(target.read_bytes()))
    if not sys.argv[1:]:
        print("WooCommerce guest response projection verified")
        return
    shop.need(sys.argv[1:] == ["--replay"])
    source = capture.ROOT / capture.SCRIPT
    cmd = source.read_text().replace(
        "optional.catch_renew_mirror_live", "optional.catch_renew_wave_adapter"
    )
    doc = json.loads(
        subprocess.check_output(
            ["sh", "-c", cmd, capture.SCRIPT, "--isolated"],
            cwd=capture.ROOT,
            env={"PATH": "/usr/bin:/bin"},
            timeout=120,
            stdin=subprocess.DEVNULL,
        )
    )
    check(doc)
    shop.need(doc == json.loads(target.read_bytes()))
    print("Exact guest projection replay")


if __name__ == "__main__":
    main()
