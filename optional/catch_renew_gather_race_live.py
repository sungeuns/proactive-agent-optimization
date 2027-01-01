"""Simultaneous PHP reader and writer inside the disposable CLI-only shop."""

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
from . import catch_renew_wave_live as fixture
from .woo import runtime

HERE = Path(__file__).resolve().parent
CASES = ("quiet", "mid", "during", "late", "unmarked", "stopped")


def exercise(ask, pool, seq, scene, n, stock, rep):
    keys = list(fixture.plan.SKUS[:n])
    if stock:
        keys = ["OW-C", *[k for k in keys if k not in ("OW-C", "OW-D")], "OW-D"]
    if rep:
        keys.reverse()
    pair = [keys[0], keys[-1]]
    args = {"skus": keys, "stock": stock, "seq": seq, "scene": scene}

    def lab(op):
        return ask("shelf", op="gr_" + op, **args)

    def carts():
        tasks = [
            pool.submit(ask, "shelf", op="cart", zone="04524", sku=k) for k in pair
        ]
        return [t.result() for t in tasks]

    before = lab("reset")
    first = carts()
    t0 = time.monotonic_ns()
    writer = pool.submit(lab, "write") if scene != "quiet" else None
    sample = lab("read")
    written = writer.result() if writer else None
    mark = lab("publish")
    t1 = time.monotonic_ns()
    # Record the budget cost of one fresh read only after observed inconsistency.
    if sample["v0"] != sample["v1"] or sample["v1"] != mark[1] or mark[1] % 2:
        retry = lab("retry")
        second = lab("publish")
        t2 = time.monotonic_ns()
    else:
        retry = second = t2 = None
    last = carts()
    print(
        seq,
        scene,
        n,
        "stock" if stock else "price",
        sample["cache0"],
        sample["cache1"],
        sample["v0"],
        sample["v1"],
        mark[1],
        (t1 - t0) // 1000000,
        file=sys.stderr,
        flush=True,
    )
    return {
        **args,
        "before": before,
        "read": sample,
        "written": written,
        "mark": mark,
        "retry": retry,
        "second": second,
        "first": first,
        "last": last,
        "t0": t0,
        "t1": t1,
        "t2": t2,
    }


def trial(rep, probe):
    with (
        runtime.store(zone="Asia/Seoul", bytecode=True) as ask,
        ThreadPoolExecutor(max_workers=2) as pool,
    ):
        out = {"versions": ask("versions"), "ids": ask("shelf", op="setup")}
        out["expanded"] = ask("shelf", op="expand", keys=list(fixture.plan.SKUS[8:]))
        out["state"] = ask(
            "shelf",
            op="change",
            prices=dict.fromkeys(fixture.plan.SKUS, 96000),
            rates={"04524": 4000, "63122": 4001},
            out=None,
            reserve=None,
            extra="",
        )
        scenes = [(s, n, h) for n in (8, 64) for h in (False, True) for s in CASES]
        if rep:
            scenes.reverse()
        if probe:
            scenes = [
                ("mid", 64, False),
                ("during", 8, True),
                ("late", 64, True),
                ("unmarked", 8, False),
                ("stopped", 8, True),
            ]
        out["cases"] = [
            exercise(ask, pool, i, *args, rep) for i, args in enumerate(scenes, 1)
        ]
        out["end"] = ask("shelf", op="close")
        return out


def run(probe):
    shop.need(
        socket.if_nameindex() == [(1, "lo")]
        and HERE == Path("/lab/optional")
        and not Path("/home").exists()
    )
    os.umask(0o077)
    root = runtime.HERE
    source = (root / "bootstrap.php").read_text()
    tag = "if ($role==='store_return')"
    anchor = "if ($input['op']==='close')"
    shelf = (HERE / "catch_renew_shelfstart_woo.php").read_text()
    shop.need(source.count(tag) == shelf.count(anchor) == 1)
    step = (
        fixture.EXPAND
        + "\nif (str_starts_with($input['op'],'gr_')) require __DIR__.'/race.php';\n"
    )
    with tempfile.TemporaryDirectory() as tmp, patch.object(runtime, "HERE", Path(tmp)):
        (runtime.HERE / "bootstrap.php").write_text(
            source.replace(tag, shop.HOOK + tag)
        )
        (runtime.HERE / "patch.php").write_bytes((root / "patch.php").read_bytes())
        (runtime.HERE / "shelf.php").write_text(shelf.replace(anchor, step + anchor))
        (runtime.HERE / "race.php").write_bytes(
            (HERE / "catch_renew_gather_race.php").read_bytes()
        )
        result = [trial(rep, probe) for rep in range(1 if probe else 2)]
    print(json.dumps(result, separators=(",", ":")))


if __name__ == "__main__":
    shop.need(sys.argv[1:] in (["--probe"], ["--run"]))
    run(sys.argv[1] == "--probe")
