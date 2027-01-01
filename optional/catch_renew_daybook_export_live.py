"""Cross-check the built-in exporter without publishing an endpoint or starting a display."""

import json
import sys
from unittest.mock import patch

from . import catch_renew_daybook_cases as plan
from . import catch_renew_daybook_live as live


def study(root, mode):
    with live.lab.service(root) as ctx:
        ask, meta, _, _, log = ctx
        ids = ask("shelf", op="rp_create")
        meta["catalog"] = ids
        ctx = (ask, meta | {"ids": ids}, *ctx[2:])
        panels = []
        for i in range(8):
            update = ask("shelf", op="book_set", prices=plan.prices(i), history=i < 7)
            export = ask("shelf", op="export")
            public = ask("shelf", op="public")
            keys = plan.SKUS if mode == "first" else list(reversed(plan.SKUS))
            carts = {k: live.observation(ctx, k) for k in keys}
            panels.append(
                {"update": update, "export": export, "public": public, "carts": carts}
            )
            print(i, flush=True, file=sys.stderr)
        meta["panels"] = panels
        meta["metrics"] = [json.loads(x) for x in log.read_text().splitlines()]
    return meta


if __name__ == "__main__":
    with patch.object(live, "study", study):
        live.main(sys.argv[1])
