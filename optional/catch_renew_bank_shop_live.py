"""Read real guest carts from two disposable local WooCommerce installations."""

import json
import socket
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import catch_renew_shelfstart_batch_live as batch
from .catch_renew_bank_shop_fixture import SKUS, ZONES, inputs

need = batch.need


def trial(home, zone):
    with batch.prior.store(home) as (ask, _call):
        batch.fixture(home)
        file = home / "clerk.php"
        file.write_text(
            file.read_text().split("ow_reply(match($input")[0]
            + Path(__file__)
            .with_name("catch_renew_bank_shop.php")
            .read_text()
            .removeprefix("<?php")
        )
        skus = [sku for sku, _ in ask("clerk", op="setup")[:8]]
        need(skus == list(SKUS))
        out = {
            "versions": ask("versions"),
            "zone": ZONES[zone],
            "skus": skus,
            "days": [],
        }

        def guest(sku):
            return ask("clerk", op="guest", sku=sku, zip=ZONES[zone])

        with ThreadPoolExecutor(max_workers=4) as pool:
            for day in range(29):
                row = {"day": day}
                for step in ("early", "settled"):
                    row[step] = ask(
                        "clerk",
                        op="change",
                        zone=zone,
                        changes=inputs(day, step == "settled"),
                    )
                row["guests"] = list(pool.map(guest, skus))
                out["days"].append(row)
                if day % 7 == 0:
                    print("zone", zone, "day", day, file=sys.stderr, flush=True)
        out["end"] = ask("clerk", op="close")
        return out


if __name__ == "__main__":
    need(
        Path.cwd() == batch.ROOT
        and [n for _, n in socket.if_nameindex()] == ["lo"]
        and sys.argv[1:] == ["--run"]
    )
    for zone in range(2):
        with tempfile.TemporaryDirectory() as tmp:
            print(
                json.dumps(
                    trial(Path(tmp), zone),
                    sort_keys=True,
                    separators=(",", ":"),
                ),
                flush=True,
            )
