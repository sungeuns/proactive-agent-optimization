"""Synthetic, isolated WooCommerce writes with independent Store API cart barriers."""

import json
import os
import socket
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import catch_renew_clerk_live as lab
from . import catch_renew_tracegap_woo_cases as design
from .catch_renew_shelfstart_woo_live import SKUS, need

HERE = Path(__file__).resolve().parent
stamp = time.monotonic_ns


def exercise(home, repeat, probe):
    zone = design.ZONES[int(repeat)]
    with lab.store(home) as (ask, _), ThreadPoolExecutor(max_workers=1) as pool:
        shelf = (HERE / "catch_renew_shelfstart_woo.php").read_text()
        anchor = "if ($input['op']==='close')"
        step = (
            (HERE / "catch_renew_tracegap_woo_lab.php")
            .read_text()
            .removeprefix("<?php")
        )
        (home / "clerk.php").write_text(shelf.replace(anchor, step + "\n" + anchor))
        ids = ask("clerk", op="setup")
        report = {"versions": ask("versions"), "ids": ids, "zone": zone, "rows": []}

        def cart():
            begin = stamp()
            receipt = ask("clerk", op="cart", sku="OW-C", zone=zone)
            return {"begin": begin, "receipt": receipt, "end": stamp()}

        def run(folder, steps):
            folder.mkdir()
            start = stamp()
            writer = pool.submit(
                ask, "clerk", op="trace", steps=steps, zone=zone, dir=str(folder)
            )
            carts = []
            for i in range(1, len(steps) + 1):
                while not (folder / f"ready{i}").exists():
                    if writer.done():
                        writer.result()
                        raise ValueError("No checkpoint")
                    need(stamp() - start < 25_000_000_000)
                    time.sleep(0.001)
                carts.append(cart())
                (folder / f"next{i}").touch()
            writes = writer.result()
            end = stamp()
            events = [
                json.loads(s) for s in (folder / "events").read_text().splitlines()
            ]
            need(events and events[-1]["signal"] == "end")
            return {
                "start": start,
                "writes": writes,
                "carts": carts,
                "events": events,
                "end": end,
            }

        for n, (case, mode) in enumerate(design.matrix(repeat, probe)):
            prepared = ask(
                "clerk",
                op="change",
                prices={k: 96000 for k in SKUS},
                rates={"04524": 4000, "63122": 4000},
                out=None,
                reserve=None,
                extra="",
            )
            before = cart()
            path = design.PATHS[case]
            groups = [path] if mode == "together" else [[x] for x in path]
            calls = [
                run(home / f"case{n}-{i}", steps) for i, steps in enumerate(groups)
            ]
            after = cart()
            report["rows"].append(
                {
                    "case": case,
                    "mode": mode,
                    "prepared": prepared,
                    "before": before,
                    "calls": calls,
                    "after": after,
                }
            )
            print(
                zone,
                case,
                mode,
                [(e["signal"], e["total"]) for c in calls for e in c["events"]],
                flush=True,
                file=sys.stderr,
            )
        report["close"] = ask("clerk", op="close")
        return report


if __name__ == "__main__":
    need(
        socket.if_nameindex() == [(1, "lo")]
        and HERE == Path("/lab/optional")
        and not Path("/home").exists()
        and sys.argv[1:] in (["--probe"], ["--run"])
    )
    os.umask(0o077)
    probe = sys.argv[1] == "--probe"
    records = []
    for i in range(1 if probe else 2):
        with tempfile.TemporaryDirectory() as tmp:
            records.append(exercise(Path(tmp), bool(i), probe))
    print(json.dumps(records, separators=(",", ":")))
