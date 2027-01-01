"""Observe real one-minute stock expiry in a private, disposable store."""

import json
import shutil
import socket
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from .woo import runtime

HERE = Path(__file__).resolve().parent


def prepare(folder):
    src = (runtime.HERE / "bootstrap.php").read_text()
    tag = "if ($role==='discovery') {"
    if src.count(tag) != 1:
        raise ValueError("Unexpected bootstrap")
    (folder / "bootstrap.php").write_text(
        src.replace(tag, "if ($role==='unhold') require __DIR__.'/unhold.php';\n" + tag)
    )
    shutil.copyfile(runtime.HERE / "patch.php", folder / "patch.php")
    shutil.copyfile(HERE / "catch_renew_unhold.php", folder / "unhold.php")


def trial():
    rows = []
    with runtime.store(bytecode=True) as ask:
        versions = ask("versions")
        seed = ask("unhold", op="setup")
        base = int(time.time()) + 2
        for i in range(85):
            time.sleep(max(0, base + i - 0.24 - time.time()))
            r = ask("unhold", op="tick", tick=i, base=base)
            rows.append(r)
            if r["acts"] or i % 10 == 0 or i == 84:
                print(
                    i,
                    r["end"] - (base + i) * 1000,
                    [x[0] for x in r["events"]],
                    [c[2] for c in r["cart"]],
                    file=sys.stderr,
                    flush=True,
                )
        done = ask("unhold", op="close")
    return {
        "versions": versions,
        "seed": seed,
        "base": base,
        "ticks": rows,
        "closed": done,
    }


if __name__ == "__main__":
    if Path.cwd() != Path("/lab") or [k for _, k in socket.if_nameindex()] != ["lo"]:
        raise SystemExit(1)
    with tempfile.TemporaryDirectory() as tmp:
        prepare(Path(tmp))
        with patch.object(runtime, "HERE", Path(tmp)):
            print(json.dumps(trial(), separators=(",", ":")))
