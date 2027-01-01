"""Run from its network-isolated bwrap companion only."""

import json
import socket
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import catch_renew_shelfstart_batch_live as batch

need = batch.need
ZONES = ["63122", "04524"]


def run(home, reverse, late):
    with batch.prior.store(home) as (ask, _call):
        batch.fixture(home)
        file = home / "clerk.php"
        file.write_text(
            file.read_text().split("ow_reply(match($input")[0]
            + Path(__file__)
            .with_name("catch_renew_doorbell_source.php")
            .read_text()
            .removeprefix("<?php")
        )
        skus = [sku for sku, _ in ask("clerk", op="setup")[:8]]
        out = {
            "versions": ask("versions"),
            "order": reverse,
            "skus": skus,
            "frames": [],
        }

        def guest(key):
            return ask("clerk", op="guest", sku=key[0], zip=key[1])

        keys = [(sku, z) for sku in skus for z in ZONES]
        with ThreadPoolExecutor(max_workers=4) as pool:
            for r in range(1, 8):
                f = ask(
                    "clerk",
                    op="phase",
                    rev=r,
                    reverse=reverse,
                    late=late,
                    track="--track" in sys.argv,
                )
                f["carts"] = list(pool.map(guest, keys))
                out["frames"].append(f)
                print(
                    "shop",
                    int(reverse) + 1,
                    "phase",
                    r,
                    "hooks",
                    len(f["events"]),
                    "ms",
                    f["at"] - f["start"],
                    flush=True,
                    file=sys.stderr,
                )
                if r == 4:
                    now = time.time_ns() // 1000000
                    need(now < f["target"])
                    time.sleep((f["target"] + 200 - now) / 1000)
                    out["late"] = list(pool.map(guest, [(skus[6], z) for z in ZONES]))
                    if late:
                        time.sleep(
                            max(
                                0,
                                (f["target"] + 1200 - time.time_ns() // 1000000) / 1000,
                            )
                        )
        out["end"] = ask("clerk", op="close")
        return out


if __name__ == "__main__":
    need(
        Path.cwd() == batch.ROOT
        and [n for _, n in socket.if_nameindex()] == ["lo"]
        and sys.argv[1:] in (["--run"], ["--run", "--late"], ["--run", "--track"])
    )
    for reverse in (False, True):
        with tempfile.TemporaryDirectory() as tmp:
            print(
                json.dumps(
                    run(Path(tmp), reverse, "--late" in sys.argv),
                    sort_keys=True,
                    separators=(",", ":"),
                ),
                flush=True,
            )
