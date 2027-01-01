"""Scale sweep on a local, guarded, single-worker WooCommerce fixture."""

import json
import sys
from unittest.mock import patch

from . import catch_renew_wave_cases as plan
from . import catch_renew_wave_live as live

SIZES = (1, 2, 4, 8, 16, 32, 64)
ARMS = ("cart", "one", "all", "catalog", "eight")


def study(root, mode):
    sign = -1 if mode == "repeat" else 1
    with live.lab.service(root) as ctx:
        ask, meta, _, _, log = ctx
        meta["expanded"] = ask("shelf", op="expand", keys=list(plan.SKUS[8:]))
        meta["warm"] = live.query(ctx, "cart", ["OW-A"])[0]
        meta["sale"] = ask("shelf", op="clock", **plan.settings("risk", 30))
        rows = meta["sweep"] = {}
        for n in SIZES[::sign]:
            costs = rows[str(n)] = {}
            for arm in ARMS[::sign]:
                keys = plan.SKUS[: 64 if arm == "catalog" else n][::sign]
                rule = "all" if arm == "catalog" else arm
                costs[arm] = [
                    live.query(ctx, p, chunk)[0] for p, chunk in plan.groups(rule, keys)
                ]
                live.need(live.stamp() < meta["sale"]["base"] * 1000 + 30000)
            print(
                mode,
                n,
                {
                    k: (v[-1]["end"] - v[0]["start"]) // live.MS
                    for k, v in costs.items()
                },
                file=sys.stderr,
                flush=True,
            )
        meta["metrics"] = [json.loads(line) for line in log.read_text().splitlines()]
    return meta


if __name__ == "__main__":
    with patch.object(live, "study", study):
        live.main(sys.argv[1])
