"""Tighter renewal sensitivity. Generate one changed JS setting in the private namespace."""

import os
import socket
import tempfile
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_honour_stall_live as base


def render(src):
    for a, b in [
        ("now + 280", "now + 100"),
        ("setTimeout(renew, 75)", "setTimeout(renew, 30)"),
    ]:
        base.need(src.count(a) == 1)
        src = src.replace(a, b)
    return src


def main():
    base.need(
        Path.cwd() == Path("/lab")
        and os.environ.get("DISPLAY") is None
        and socket.if_nameindex() == [(1, "lo")]
    )
    with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
        js = "catch_renew_honour_stall_live.cjs"
        home = Path(tmp)
        for name in ("catch_renew_honour_stall_run.sh", "native_display.py"):
            (home / name).write_bytes((base.HERE / name).read_bytes())
        (home / js).write_text(render((base.HERE / js).read_text()))
        with (
            patch.object(base, "HERE", home),
            patch.object(base, "SCENES", base.SCENES[2:6]),
        ):
            base.main()


if __name__ == "__main__":
    main()
