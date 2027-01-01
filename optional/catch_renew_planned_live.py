"""Read the default guest renderers while actual test-store schedules advance."""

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
            marker, "if ($role==='planned') require __DIR__.'/planned.php';\n" + marker
        )
    )
    for name in ("patch.php", "hooks.php"):
        shutil.copyfile(runtime.HERE / name, path / name)
    shutil.copyfile(HERE / "catch_renew_planned.php", path / "planned.php")


def trial(zone):
    with runtime.store(zone, bytecode=True) as ask:
        versions = ask("versions")
        first = 0
        steps = []
        for op, offset in [
            ("seed", None),
            ("publish", None),
            ("reschedule", None),
            ("correct", None),
            ("run", 0.15),
            ("run", 7.15),
            ("run", 12.15),
            ("run", 19.15),
        ]:
            if offset is not None:
                time.sleep(max(0, first + offset - time.time()))
            change = ask("planned", op=op, first=first)
            first = change["first"]
            read = ask("planned", op="read", first=first)
            steps.append([change, read])
            print(
                zone,
                op,
                read["end"] - first * 1000,
                len(change["body"]),
                sum(r[1][2] for r in read["body"]),
                file=sys.stderr,
                flush=True,
            )
        return {"versions": versions, "steps": steps}


if __name__ == "__main__":
    if Path.cwd() != Path("/lab") or [k for _, k in socket.if_nameindex()] != ["lo"]:
        raise SystemExit(1)
    with tempfile.TemporaryDirectory() as tmp:
        prepare(Path(tmp))
        with patch.object(runtime, "HERE", Path(tmp)):
            stores = [trial(zone) for zone in ("Asia/Seoul", "America/New_York")]
    print(json.dumps(stores, separators=(",", ":")))
