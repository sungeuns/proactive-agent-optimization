"""Synthetic Woo zones across two new stores, constrained to a disposable Linux namespace."""

import json
import socket
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_blindspot as audit
from .woo import runtime


def trial(index, smoke):
    with runtime.store(bytecode=True) as ask:
        doc = {
            "index": index,
            "versions": ask("versions"),
            "seed": ask("blindspot", op="setup"),
        }
        rows = []
        for i, mask in enumerate(
            [[0, 0, 0], [15, 10, 5], [10, 5, 10], [0, 0, 0]]
            if smoke
            else audit.schedules(index)
        ):
            state = ask("blindspot", op="state", mask=mask)
            carts = [ask("blindspot", op="guest", zone=z) for z in [0, 1]]
            row = {"state": state, "guest": carts}
            audit.check_row(row, mask)
            rows.append(row)
            if i % 10 == 9:
                print("store", index, "frames", i + 1, file=sys.stderr, flush=True)
        doc.update(rows=rows, end=ask("blindspot", op="close"))
        return doc


if __name__ == "__main__":
    if (
        Path.cwd() != Path("/lab")
        or [k for _, k in socket.if_nameindex()] != ["lo"]
        or sys.argv[1:] not in (["--smoke"], ["--run"])
    ):
        raise SystemExit(1)
    smoke = sys.argv[1:] == ["--smoke"]
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        src = (runtime.HERE / "bootstrap.php").read_text()
        tag = "if ($role==='discovery') {"
        if src.count(tag) != 1:
            raise ValueError("Unexpected bootstrap")
        (folder / "bootstrap.php").write_text(
            src.replace(
                tag,
                "if ($role==='blindspot') require __DIR__.'/blindspot.php';\n" + tag,
            )
        )
        for name, fp in [
            ("patch.php", runtime.HERE / "patch.php"),
            (
                "blindspot.php",
                Path(__file__)
                .with_suffix(".php")
                .with_name("catch_renew_blindspot.php"),
            ),
        ]:
            (folder / name).write_text(fp.read_text())
        with patch.object(runtime, "HERE", folder):
            output = [trial(i, smoke) for i in range(1 if smoke else 2)]
            print(json.dumps(output, separators=(",", ":")))
