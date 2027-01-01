"""Native batch versus independent single-item trials, offline disposable stores only."""

import json
import os
import socket
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_shelfstart_woo_live as shop
from .woo import runtime

HERE = Path(__file__).resolve().parent
SOURCE = HERE / "catch_renew_finishline_native.php"
SHELF = HERE / "catch_renew_shelfstart_woo.php"
ARMS = ["serial", "two", "plain", "reset", "split", "loop"]
ZONES = ("04524", "63122")
MODES = ("base", "fee", "held")
PRICES = (95000, 96000, 96000, 96001, 96000, 95000, 97000, 96000)
OP = {"serial": "fresh", "two": "fresh", "split": "reset"}


def capture(ask, arm, zone, skus, workers):
    step = {"serial": 1, "two": 1, "split": 4}.get(arm, 8)
    chunks = [skus[i : i + step] for i in range(0, 8, step)]
    start = time.monotonic_ns()

    def one(chunk):
        opening = time.monotonic_ns()
        result = ask(
            "shelf", op="native", skus=chunk, zone=zone, which=OP.get(arm, arm)
        )
        finish = time.monotonic_ns()
        return [opening, finish, result]

    parts = (
        list(workers.map(one, chunks))
        if arm in ("two", "split")
        else [one(c) for c in chunks]
    )
    return {"arm": arm, "parts": parts, "start": start, "stop": time.monotonic_ns()}


def trial(rep, probe):
    with (
        runtime.store(zone="Asia/Seoul", bytecode=True) as ask,
        ThreadPoolExecutor(max_workers=2) as pool,
    ):
        data = {
            "versions": ask("versions"),
            "ids": ask("shelf", op="setup"),
            "scenes": [],
        }
        skus = shop.SKUS[::-1] if rep else shop.SKUS
        groups = [(mode, zone) for mode in MODES for zone in ZONES]
        if rep:
            groups.reverse()
        for i, (mode, zone) in enumerate(groups):
            state = ask(
                "shelf",
                op="change",
                prices=dict(zip(shop.SKUS, PRICES, strict=True)),
                rates={"04524": 4000, "63122": 4001},
                out="OW-H" if mode == "held" else None,
                reserve="OW-C" if mode == "held" else None,
                extra="" if mode == "base" else "OW-B",
            )
            public = ask("shelf", op="public")
            if not i:
                data["warm"] = [capture(ask, a, zone, skus, pool) for a in ARMS]
                if probe:
                    break
            order = ARMS[i:] + ARMS[:i]
            scene = {
                "mode": mode,
                "zone": zone,
                "state": state,
                "public": public,
                "arms": [capture(ask, a, zone, skus, pool) for a in order],
            }
            data["scenes"].append(scene)
            print(
                rep,
                mode,
                zone,
                [
                    (r["arm"], round((r["stop"] - r["start"]) / 1e6))
                    for r in scene["arms"]
                ],
                file=sys.stderr,
                flush=True,
            )
        data["end"] = ask("shelf", op="close")
        return data


def run(probe):
    shop.need(socket.if_nameindex() == [(1, "lo")] and HERE == Path("/lab/optional"))
    os.umask(0o077)
    root = runtime.HERE
    bootstrap = (root / "bootstrap.php").read_text()
    shelf = SHELF.read_text()
    tag = "if ($role==='store_return')"
    op = "if ($input['op']==='close')"
    shop.need(bootstrap.count(tag) == shelf.count(op) == 1)
    with tempfile.TemporaryDirectory() as tmp, patch.object(runtime, "HERE", Path(tmp)):
        (runtime.HERE / "bootstrap.php").write_text(
            bootstrap.replace(tag, shop.HOOK + tag)
        )
        (runtime.HERE / "patch.php").write_bytes((root / "patch.php").read_bytes())
        (runtime.HERE / "shelf.php").write_text(
            shelf.replace(
                op, "if ($input['op']==='native') require __DIR__.'/native.php';\n" + op
            )
        )
        (runtime.HERE / "native.php").write_bytes(SOURCE.read_bytes())
        doc = {"runs": [trial(i, probe) for i in range(1 if probe else 2)]}
    print(json.dumps(doc, separators=(",", ":")))


if __name__ == "__main__":
    shop.need(sys.argv[1:] in (["--probe"], ["--run"]))
    run(sys.argv[1] == "--probe")
