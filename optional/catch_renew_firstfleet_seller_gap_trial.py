"""Construct paired histories where evidence eventually falls outside the public view."""

import json
import socket
import tempfile
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from .catch_renew_firstfleet_seller_live import HERE, PLUGIN, prepare, runtime

BANDS = tuple(range(90_000, 110_001, 5000))
LAST = 64
FEE = 5000


def inputs(seq):
    def amount(i):
        value = BANDS[i // 2]
        if seq == 1:
            return 112_000
        if seq == 2:
            return value - 1000
        if seq == 3:
            return value + (i % 2 == 0)
        return value - (seq - 3)

    return [amount(i) - FEE for i in range(2 * len(BANDS))]


def sources():
    paths = [
        runtime.ROOT / "research/catch-renew-firstfleet-seller-gap-plan.ko.md",
        PLUGIN,
        runtime.HERE / "bootstrap.php",
        runtime.HERE / "runtime.py",
        HERE / "catch_renew_firstinbox_store.php",
        HERE / "catch_renew_firstfleet_seller_live.py",
        HERE / "catch_renew_firstfleet_seller_gap_run.sh",
        Path(__file__).resolve(),
    ]
    return {
        str(p.relative_to(runtime.ROOT)): sha256(p.read_bytes()).hexdigest()
        for p in paths
    }


def series(ask):
    def api(op, **kw):
        return ask("firstinbox", op=op, **kw)

    data = {
        "version": ask("versions"),
        "seed": api("seed", prices=inputs(1)),
        "steps": [],
    }
    for seq in range(1, LAST + 1):
        rows = api("commit", prices=inputs(seq), fee=FEE, ttl=900)
        step = {"commit": rows, "export": api("export")}
        if seq in (2, LAST):
            step["carts"] = [
                api("prime" if seq == 2 else "return", slot=i) for i in range(10)
            ]
        data["steps"].append(step)
    data["orders"] = api("end")
    return data


def measure():
    if socket.if_nameindex() != [(1, "lo")] or Path.cwd() != Path("/lab"):
        raise RuntimeError("Use the seller gap lab launcher")
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        prepare(folder)
        with (
            patch.object(runtime, "HERE", folder),
            runtime.store("UTC", bytecode=True) as ask,
        ):
            return series(ask)


if __name__ == "__main__":
    files = sources()
    result = measure()
    if files != sources():
        raise RuntimeError("Changed FirstFleet gap lab files")
    print(json.dumps({"sources": files, **result}, separators=(",", ":")))
