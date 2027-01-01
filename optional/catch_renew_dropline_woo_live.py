"""Isolated Woo dispatcher. No worker ever reads an installation path from the caller."""

import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import catch_renew_clerk_live as lab

HERE = Path(__file__).resolve().parent


def install(home):
    source = (HERE / "catch_renew_dropboard_woo_lab.php").read_text()
    addon = (
        (HERE / "catch_renew_dropline_woo_lab.php").read_text().removeprefix("<?php")
    )
    tag = "if ($op === 'setup')"
    all_skus = "[...OfferWatchDropBoard::SKUS,'OW-Z']"
    if source.count(tag) != 1 or source.count(all_skus) != 1:
        raise ValueError("unexpected fixture")
    (home / "clerk.php").write_text(
        source.replace(all_skus, "['OW-D']").replace(tag, addon + "\n" + tag)
    )


def run(home):
    with (
        lab.store(home) as (ask, _),
        ThreadPoolExecutor(1) as edits,
        ThreadPoolExecutor(6) as reads,
    ):
        install(home)
        if ask("clerk", op="setup") != {"OW-D": 10}:
            raise RuntimeError("unexpected shop")
        write = threading.Lock()

        def serve(seq, op, price):
            try:
                if op == "quote":
                    c = ask("clerk", op="cart", sku="OW-D")
                    t = c["result"]
                    if (
                        c["status"] != 201
                        or t["total_shipping"] is not None
                        or t["total_fees"] != "0"
                        or t["total_tax"] != "0"
                        or t["total_price"] != t["total_items"]
                    ):
                        raise ValueError
                    result = {
                        "begin": c["begin"],
                        "end": c["end"],
                        "amount": int(t["total_price"]),
                    }
                elif op in ("save", "read"):
                    result = ask("clerk", op=op, amount=price)
                else:
                    raise ValueError
            except (
                RuntimeError,
                OSError,
                ValueError,
                TypeError,
                KeyError,
                subprocess.SubprocessError,
            ):
                result = None
            with write:
                print(json.dumps([seq, result]), flush=True)

        # Warm the same entry points without creating any customer account.
        initial = ask("clerk", op="read")
        if (
            initial["amount"] != 120000
            or ask("clerk", op="cart", sku="OW-D")["result"]["total_price"] != "120000"
        ):
            raise ValueError("baseline")
        print("ready", flush=True)
        for line in sys.stdin:
            seq, op, price = json.loads(line)
            (edits if op == "save" else reads).submit(serve, seq, op, price)
        reads.shutdown()
        edits.shutdown()
        if ask("clerk", op="close") != [0, 0, 0]:
            raise ValueError("unexpected residue")


if __name__ == "__main__":
    if not (
        HERE == Path("/lab/optional")
        and socket.if_nameindex() == [(1, "lo")]
        and not Path("/home").exists()
        and len(sys.argv) == 1
    ):
        raise SystemExit(1)
    os.umask(0o077)
    with tempfile.TemporaryDirectory() as tmp:
        run(Path(tmp))
