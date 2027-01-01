"""Offline Store API laboratory for the FirstPlan study."""

import json
import socket
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_firstplan_store_policy as rules
from .woo import runtime


def series(ask, zone):
    def call(op, **kw):
        return ask("firstplan", op=op, **kw)

    def cart(slot, arm, op="return", remaining=rules.CAP):
        return call(op, slot=slot, arm=arm, remaining=remaining)

    result = {
        "versions": ask("versions"),
        "seed": call("seed", prices=rules.PRICES),
        "frames": [],
    }
    states = {m: rules.empty(zone) for m in ("all", *rules.TRIAL)}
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
        frame = {"public": call("read"), "trials": {}}
        tick = frame["public"]["at"]
        if not i:
            for m, state in states.items():
                frame["trials"][m] = [cart(slot, m, "prime") for slot in state]
                for row in frame["trials"][m]:
                    rules.remember(state, row, 0)
        else:
            prior = result["frames"][-1]["public"]
            for m in rules.TRIAL:
                state = states[m]
                order = rules.rank(m, state, prior, tick)
                budget = rules.CAP - rules.charge(m)
                chosen = frame["trials"][m] = []
                for slot in order:
                    if not budget:
                        break
                    row = cart(slot, m, remaining=budget)
                    chosen.append(row)
                    rules.remember(state, row, i)
                    budget -= len(row[3])
            frame["trials"]["all"] = [cart(slot, "all") for slot in states["all"]]
            frame["fresh"] = [cart(slot, "fresh", "fresh") for slot in states["all"]]
        frame["after"] = call("read")
        result["frames"].append(frame)
    result["orders"] = call("end")[0]
    return result


def measure(zone):
    src = (runtime.HERE / "bootstrap.php").read_text()
    tag = "if ($role==='discovery') {"
    boot = "require ABSPATH.'wp-settings.php';"
    if src.count(tag) != 1 or src.count(boot) != 1:
        raise RuntimeError("Unexpected lab bootstrap")
    src = src.replace(
        boot,
        "if ($role==='firstplan') $_SERVER['REQUEST_URI']='/wp-json/wc/store/v1/'.($input['op']==='read'?'products':'cart');\n"
        + boot,
    )
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        (folder / "bootstrap.php").write_text(
            src.replace(
                tag, "if ($role==='firstplan') require __DIR__.'/store.php';\n" + tag
            )
        )
        (folder / "store.php").write_bytes(
            Path(__file__).with_name("catch_renew_firstplan_store.php").read_bytes()
        )
        with (
            patch.object(runtime, "HERE", folder),
            runtime.store(zone, bytecode=True) as ask,
        ):
            return series(ask, zone)


if __name__ == "__main__":
    if Path.cwd() != Path("/lab") or socket.if_nameindex() != [(1, "lo")]:
        raise RuntimeError("Use the isolated lab")
    observations = [measure(zone) for zone in ("UTC", "Asia/Seoul")]
    print(json.dumps(observations, separators=(",", ":")))
