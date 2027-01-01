"""Private worker. Only the synthetic inventory is writable."""

import os
import socket
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_firstpage_live as seed


def install(home):
    worker = seed.worker(home)
    (home / "burst.php").write_bytes(Path(__file__).with_suffix(".php").read_bytes())
    return worker


if __name__ == "__main__":
    if (
        seed.lab.gate.HERE != Path("/lab/optional")
        or socket.if_nameindex() != [(1, "lo")]
        or Path("/home").exists()
        or len(sys.argv) != 1
    ):
        raise SystemExit(1)
    os.umask(0o077)
    with (
        tempfile.TemporaryDirectory() as tmp,
        patch.object(seed.lab, "worker", install),
    ):
        seed.lab.run(Path(tmp))
