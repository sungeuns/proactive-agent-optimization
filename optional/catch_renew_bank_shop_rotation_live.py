"""Run the unchanged WooCommerce harness with a different sale calendar."""

import json
import socket
import sys
import tempfile
from functools import partial
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_bank_shop_live as live
from .catch_renew_bank_shop_rotation_cases import inputs

if __name__ == "__main__":
    live.need(
        Path.cwd() == live.batch.ROOT
        and [n for _, n in socket.if_nameindex()] == ["lo"]
        and sys.argv[1:] == ["--run"]
    )
    for zone in range(2):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(live, "inputs", partial(inputs, zone=zone)),
        ):
            print(
                json.dumps(
                    live.trial(Path(tmp), zone), sort_keys=True, separators=(",", ":")
                ),
                flush=True,
            )
