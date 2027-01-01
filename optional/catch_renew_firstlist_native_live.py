"""Run only via the sibling namespace script. Emit synthetic Store API observations."""

import json
import socket
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from .woo import runtime


def measure(zone):
    src = (runtime.HERE / "bootstrap.php").read_text()
    tag = "if ($role==='discovery') {"
    if src.count(tag) != 1:
        raise RuntimeError("Unexpected lab bootstrap")
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        (folder / "bootstrap.php").write_text(
            src.replace(
                tag, "if ($role==='firstlist') require __DIR__.'/native.php';\n" + tag
            )
        )
        (folder / "native.php").write_bytes(
            Path(__file__).with_name("catch_renew_firstlist_native.php").read_bytes()
        )
        with (
            patch.object(runtime, "HERE", folder),
            runtime.store(zone, bytecode=True) as ask,
        ):
            row = {"versions": ask("versions")}
            for op in (
                "seed",
                "race",
                "fixed",
                "hide",
                "hidden",
                "empty",
                "sold",
                "fill",
                "back",
                "noise",
                "busy",
                "editorial",
            ):
                row[op] = ask("firstlist", op=op, t=row.get("race", {}).get("t"))
            return row


if __name__ == "__main__":
    if Path.cwd() != Path("/lab") or socket.if_nameindex() != [(1, "lo")]:
        raise RuntimeError("Use the isolated lab")
    observations = []
    for zone in ("UTC", "Asia/Seoul"):
        print(zone, file=sys.stderr, flush=True)
        observations.append(measure(zone))
    print(json.dumps(observations, separators=(",", ":")))
