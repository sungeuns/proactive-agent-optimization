"""Repeat the holdout using actual sequential selection within the current scan."""

import json
import socket
import sys
import time
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_firstplan_store as study
from . import catch_renew_firstplan_store_live as live

rules = study.rules


def adaptive(ask, zone):
    def call(op, **kw):
        return ask("firstplan", op=op, **kw)

    def cart(slot, op="return", remaining=rules.CAP):
        return call(
            op, slot=slot, arm="fresh" if op == "fresh" else "all", remaining=remaining
        )

    result = {
        "versions": ask("versions"),
        "seed": call("seed", prices=rules.PRICES),
        "frames": [],
    }
    state = rules.empty(zone)
    for i, phase in enumerate(rules.PHASES):
        print(zone, phase, file=sys.stderr, flush=True)
        if i in (1, 3, 4, 5, 6, 8):
            minimum, cost = rules.SHIPPING[i]
            call("edit", min=minimum, cost=cost, short=i == 6)
        if i == 7:
            expires = result["frames"][-1]["public"]["terms"][-1]
            rules.need(time.time() < expires + 1)
            time.sleep(max(0, expires + 1.1 - time.time()))
        call("publish", announced=rules.announcement(i))
        frame = {"public": call("read"), "trials": {"adaptive": []}}
        rows = frame["trials"]["adaptive"]
        if not i:
            for slot in state:
                row = cart(slot, "prime")
                rules.remember(state, row, 0)
                rows.append(row)
        else:
            budget = rules.CAP
            seen = {}
            while budget:
                slot = study.next_cart(state, seen)
                if slot is None:
                    break
                row = cart(slot, remaining=budget)
                rows.append(row)
                budget -= len(row[3])
                if row[-1][-1][-1]:
                    rules.need(not budget)
                    break
                rules.remember(state, row, i)
                seen[slot] = row[-1][-1]
            frame["fresh"] = [cart(slot, "fresh") for slot in state]
        frame["after"] = call("read")
        result["frames"].append(frame)
    result["orders"] = call("end")[0]
    return result


if __name__ == "__main__":
    if Path.cwd() != Path("/lab") or socket.if_nameindex() != [(1, "lo")]:
        raise RuntimeError("Use the isolated lab")
    with patch.object(live, "series", adaptive):
        print(json.dumps([live.measure(z) for z in rules.ZONES], separators=(",", ":")))
