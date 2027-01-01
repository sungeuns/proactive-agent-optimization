"""Offline Store API laboratory for the first inbox study."""

import json
import socket
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from .woo import runtime


def series(ask, zone):
    prices = [94000, 94999, 95000, 95001, 96999, 97000, 97001, 98000, 99999, 100000]
    result = {
        "versions": ask("versions"),
        "seed": ask("firstinbox", op="seed", prices=prices),
        "frames": [],
    }
    order = list(range(20))
    if zone != "UTC":
        order.reverse()
    for i in range(8):
        print(zone, i, file=sys.stderr, flush=True)
        if i in (2, 3, 4, 6):
            minimum, cost = {
                2: (95000, 4000),
                3: (95000, 5000),
                4: (100000, 5000),
                6: (97000, 5000),
            }[i]
            ask("firstinbox", op="edit", min=minimum, cost=cost, short=i == 4)
        if i == 5:
            expiry = result["frames"][-1]["public"]["terms"][-1]
            if time.time() > expiry:
                raise RuntimeError("Repeat on a quieter CPU")
            time.sleep(expiry + 1.05 - time.time())
        frame = {"public": ask("firstinbox", op="read")}
        for op in ("prime",) if not i else ("return", "fresh"):
            frame[op] = [ask("firstinbox", op=op, slot=slot) for slot in order]
        frame["after"] = ask("firstinbox", op="read")
        result["frames"].append(frame)
    result["orders"] = ask("firstinbox", op="end")[0]
    return result


def measure(zone):
    src = (runtime.HERE / "bootstrap.php").read_text()
    tag = "if ($role==='discovery') {"
    boot = "require ABSPATH.'wp-settings.php';"
    if src.count(tag) != 1 or src.count(boot) != 1:
        raise RuntimeError("Unexpected lab bootstrap")
    src = src.replace(
        boot,
        "if ($role==='firstinbox') $_SERVER['REQUEST_URI']='/wp-json/wc/store/v1/'.($input['op']==='read'?'products':'cart');\n"
        + boot,
    )
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        (folder / "bootstrap.php").write_text(
            src.replace(
                tag, "if ($role==='firstinbox') require __DIR__.'/store.php';\n" + tag
            )
        )
        (folder / "store.php").write_bytes(
            Path(__file__).with_name("catch_renew_firstinbox_store.php").read_bytes()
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
