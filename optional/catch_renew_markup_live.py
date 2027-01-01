"""CLI-only disposable WooCommerce guest price and Offer rendering."""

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


def prepare(path):
    code = (runtime.HERE / "bootstrap.php").read_text()
    marker = "if ($role==='discovery') {"
    if code.count(marker) != 1:
        raise ValueError("Unexpected bootstrap")
    (path / "bootstrap.php").write_text(
        code.replace(
            marker, "if ($role==='markup') require __DIR__.'/markup.php';\n" + marker
        )
    )
    shutil.copyfile(runtime.HERE / "patch.php", path / "patch.php")
    for name in ("saves", "markup"):
        shutil.copyfile(HERE / f"catch_renew_{name}.php", path / f"{name}.php")


def store(zone):
    with runtime.store(zone, bytecode=True) as ask:
        source = ask("versions")
        anchor = int(time.time())
        steps = []

        def change(op, label, first=0):
            write = ask("markup", op=op, start=label, anchor=anchor, first=first)
            read = ask("markup", op="read")
            steps.append([label, write, read])

        change("seed", anchor - 120)
        for i, first in enumerate([103, 101, 103]):
            change("normal", 0, first)
            if i < 2:
                # A new second for the next store-wide sale label.
                time.sleep(max(0, steps[-1][2]["end"] // 1000 + 1.01 - time.time()))
                label = int(time.time())
            change("again", label)
        change("stockcheck", 0)
        change("negative", int(time.time()))
        print(zone, len(steps), file=sys.stderr, flush=True)
        return {"versions": source, "anchor": anchor, "steps": steps}


if __name__ == "__main__":
    if Path.cwd() != Path("/lab") or [k for _, k in socket.if_nameindex()] != ["lo"]:
        raise SystemExit(1)
    with tempfile.TemporaryDirectory() as tmp:
        prepare(Path(tmp))
        with patch.object(runtime, "HERE", Path(tmp)):
            shops = [store(z) for z in ("Asia/Seoul", "UTC", "America/New_York")]
    print(json.dumps(shops, separators=(",", ":")))
