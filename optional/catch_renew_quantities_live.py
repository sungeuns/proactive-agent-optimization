"""One disposable SKU. Use only via the isolated runner."""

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


def prepare(dest):
    code = (runtime.HERE / "bootstrap.php").read_text()
    marker = "if ($role==='discovery') {"
    if code.count(marker) != 1:
        raise ValueError("Unexpected bootstrap")
    (dest / "bootstrap.php").write_text(
        code.replace(
            marker,
            "if ($role==='quantities') require __DIR__.'/quantities.php';\n" + marker,
        )
    )
    shutil.copyfile(runtime.HERE / "patch.php", dest / "patch.php")
    shutil.copyfile(HERE / "catch_renew_quantities.php", dest / "quantities.php")


def trial():
    rows = []
    with runtime.store(bytecode=True) as ask:
        versions = ask("versions")

        def run(op, **kw):
            return ask("quantities", op=op, **kw)

        for display in ("", "no_amount"):
            for mode, levels in (
                ("no", [4, 3, 2, 1, 0]),
                ("yes", [4, 2, 1, 0]),
                ("notify", [4, 2, 1, 0]),
                ("single", [4, 1, 0]),
            ):
                for count in levels:
                    i = len(rows)
                    config = {
                        "index": i,
                        "count": count,
                        "mode": mode,
                        "format": display,
                    }
                    t = time.time_ns() // 1_000_000
                    if run("edit", **config) != {"sku": "QTY-1"}:
                        raise ValueError("Unexpected product")
                    row = run("public")
                    carts = []
                    for prior in (0, 1):
                        if prior and not count and mode in ("no", "single"):
                            continue
                        for q in (1, 2, 3):
                            carts.append(run("cart", q=q, prior=prior))
                    after = run("after")
                    rows.append(
                        dict(
                            config=config,
                            start=t,
                            **row,
                            carts=carts,
                            after=after,
                            end=time.time_ns() // 1_000_000,
                        )
                    )
                    print(
                        i,
                        mode,
                        count,
                        [x["result"]["status"] for x in carts],
                        file=sys.stderr,
                        flush=True,
                    )
    return {"versions": versions, "rows": rows}


if __name__ == "__main__":
    if Path.cwd() != Path("/lab") or [k for _, k in socket.if_nameindex()] != ["lo"]:
        raise SystemExit(1)
    with tempfile.TemporaryDirectory() as tmp:
        prepare(Path(tmp))
        with patch.object(runtime, "HERE", Path(tmp)):
            print(json.dumps(trial(), separators=(",", ":")))
