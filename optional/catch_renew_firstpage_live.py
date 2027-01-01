"""Disposable, networkless Store API worker for the fixed 101-product experiment."""

import os
import socket
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_dropstart_woo_live as lab

original = lab.worker


def worker(home):
    main = original(home)
    source = (lab.gate.HERE / "catch_renew_dropgate_woo_cart.php").read_text()
    prefix, mark, _ = source.partition("while (($command=fgets(STDIN))")
    if not mark:
        raise ValueError("guest bootstrap")
    (home / "warm.php").write_text(prefix + "require __DIR__.'/burst.php';\n")
    (home / "burst.php").write_bytes(Path(__file__).with_suffix(".php").read_bytes())
    return main


if __name__ == "__main__":
    if (
        lab.gate.HERE != Path("/lab/optional")
        or socket.if_nameindex() != [(1, "lo")]
        or Path("/home").exists()
        or len(sys.argv) != 1
    ):
        raise SystemExit(1)
    os.umask(0o077)
    with tempfile.TemporaryDirectory() as tmp, patch.object(lab, "worker", worker):
        lab.run(Path(tmp))
