"""Fresh CSV and cart observations inside the isolated WooCommerce lab."""

import json
import sys
from unittest.mock import patch

from . import catch_renew_crossing_woo_live as lab

SKUS = tuple("OW-" + x for x in "ABCDEFGH")
RATES = {"04524": 4000, "63122": 4001}
PRICES = (
    (96000, 96000, 96000, 96000, 97000, 96000, 96000, 96000),
    (97000, 95000, 97000, 97000, 96000, 97000, 97000, 97000),
    (96000, 95000, 95000, 95000, 95000, 95000, 96000, 95000),
    (96000, 95000, 95000, 95000, 95000, 95000, 96000, 95000),
    (95000, 96000, 96000, 96000, 97000, 96000, 96000, 97000),
    (96000, 96000, 96000, 97000, 97000, 96000, 97000, 95000),
    (97000, 96000, 96000, 96000, 96000, 96000, 96000, 95000),
    (95000, 95000, 95000, 95000, 95000, 95000, 96000, 95000),
    (96000, 96000, 96000, 96000, 97000, 96000, 96000, 96000),
)


def study(root, rep, probe):
    order = -1 if rep else 1
    with lab.service(root) as ctx:
        ask, meta, _, _, log = ctx
        meta["stages"] = []
        for i, row in enumerate(PRICES):
            state = ask(
                "shelf",
                op="change",
                prices=dict(zip(SKUS, row, strict=True)),
                rates=RATES,
                reserve="OW-C" if i == 2 else None,
                out="OW-D" if i == 1 else None,
                extra="OW-F" if i == 2 else "",
            )
            export = ask("shelf", op="export")
            public = ask("shelf", op="public")
            quotes = {
                zone: {
                    sku: lab.run_one(ctx, "one", sku, zone, 0) for sku in SKUS[::order]
                }
                for zone in tuple(RATES)[::order]
            }
            meta["stages"].append(
                {"state": state, "export": export, "public": public, "quotes": quotes}
            )
            print(rep, i, file=sys.stderr, flush=True)
        meta["metrics"] = [json.loads(s) for s in log.read_text().splitlines()]
    return meta


if __name__ == "__main__":
    with patch.object(lab, "study", study):
        lab.main()
