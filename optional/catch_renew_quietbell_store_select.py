"""The paired test, with a light signature before an isolated full recomputation."""

import json
import os
import socket
import subprocess
import sys
import tempfile
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_quietbell_store_pair as pair

cap = pair.cap
warm = pair.warm
OUT = cap.ROOT / "results/measured/catch-renew-quietbell-store-select.json"


def sources():
    files = [
        "optional/catch_renew_quietbell_store_select.py",
        "optional/catch_renew_quietbell_store_select.php",
        "research/catch-renew-quietbell-store-select-plan.ko.md",
    ]
    return {
        **pair.sources(),
        **{p: sha256((cap.ROOT / p).read_bytes()).hexdigest() for p in files},
    }


def measure():
    before = sources()
    script = (cap.ROOT / cap.SCRIPT).read_text()
    old = "optional.catch_renew_crossing_woo_live"
    if script.count(old) != 1:
        raise ValueError("Unknown wrapper")
    args = [
        "/bin/sh",
        "-c",
        script.replace(old, "optional.catch_renew_quietbell_store_select"),
        cap.SCRIPT,
        "--lab",
    ]
    records = json.loads(
        subprocess.check_output(
            args,
            cwd=cap.ROOT,
            env={"PATH": "/usr/bin:/bin"},
            stdin=subprocess.DEVNULL,
            timeout=185,
        )
    )
    if before != sources():
        raise ValueError("source drift")
    return {"sources": before, "sessions": records}


def main():
    if sys.argv[1:] == ["--capture"] and not OUT.exists():
        raw = (json.dumps(measure(), separators=(",", ":")) + "\n").encode()
        with OUT.open("xb") as dest:
            dest.write(raw)
        print(sha256(raw).hexdigest())
        return
    if (
        sys.argv[1:] != ["--lab"]
        or warm.live.shop.HERE != Path("/lab/optional")
        or Path("/home").exists()
        or Path("/run/user").exists()
        or socket.if_nameindex() != [(1, "lo")]
    ):
        raise ValueError("fresh isolated collection only")
    os.umask(0o077)
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        warm.live.prepare(home)
        loop = Path(warm.__file__).with_suffix(".php").read_text().removeprefix("<?php")
        marker = "if ($mode==='flush') shelf_need(wp_cache_flush());"
        if loop.count(marker) != 1:
            raise ValueError("Unknown warm experiment")
        with (home / "quiet.php").open("a") as dest:
            dest.write(
                Path(__file__).with_suffix(".php").read_text().removeprefix("<?php")
            )
            dest.write(
                loop.replace(marker, "if ($mode==='flush') return qb_selective();")
            )
        with patch.object(warm.live.shop.runtime, "HERE", home):
            print(json.dumps([pair.run(home, False), pair.run(home, True)]))


if __name__ == "__main__":
    main()
