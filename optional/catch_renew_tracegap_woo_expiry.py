"""Optional follow-up. Observe a real one-minute hold with no explicit release."""

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from . import catch_renew_tracegap_woo_capture as capture
from .catch_renew_shelfstart_woo import digest

STEM = "catch-renew-tracegap-woo-expiry"
OUT = capture.OUT.with_name(STEM + ".json")


def sources():
    return {
        **capture.sources(),
        **{
            str(p.relative_to(capture.ROOT)): digest(p.read_bytes())
            for p in [Path(__file__), Path(__file__).with_suffix(".php")]
        },
    }


def record():
    from . import catch_renew_clerk_live as lab
    from .catch_renew_shelfstart_woo_live import SKUS, need

    need(
        socket.if_nameindex() == [(1, "lo")]
        and str(Path(__file__).parent) == "/lab/optional"
        and not Path("/home").exists()
    )
    os.umask(0o077)
    with tempfile.TemporaryDirectory() as tmp, lab.store(Path(tmp)) as (ask, _):
        home = Path(tmp)
        shelf = Path(__file__).with_name("catch_renew_shelfstart_woo.php").read_text()
        anchor = "if ($input['op']==='close')"
        step = Path(__file__).with_suffix(".php").read_text().removeprefix("<?php")
        (home / "clerk.php").write_text(shelf.replace(anchor, step + "\n" + anchor))
        out = {"ids": ask("clerk", op="setup"), "versions": ask("versions")}
        out["prepared"] = ask(
            "clerk",
            op="change",
            prices={k: 96000 for k in SKUS},
            rates={"04524": 4000, "63122": 4000},
            out=None,
            reserve=None,
            extra="",
        )

        def cart():
            return ask("clerk", op="cart", sku="OW-C", zone="04524")

        out["initial"] = cart()
        out["start"] = ask("clerk", op="startHold", dir=tmp)
        out["held"] = cart()
        time.sleep(45)
        out["idle"] = ask("clerk", op="idle", dir=tmp)
        out["free"] = cart()
        out["drop"] = ask("clerk", op="drop", dir=tmp)
        out["final"] = cart()
        out["marks"] = [
            json.loads(line) for line in (home / "marks").read_text().splitlines()
        ]
        out["close"] = ask("clerk", op="close")
        return out


def run():
    if OUT.exists():
        raise FileExistsError(OUT)
    before = sources()
    script = (
        (capture.ROOT / capture.SCRIPT)
        .read_text()
        .replace(
            "optional.catch_renew_crossing_woo_live",
            "optional.catch_renew_tracegap_woo_expiry",
        )
    )
    data = json.loads(
        subprocess.check_output(
            ["sh", "-c", script, capture.SCRIPT, "--inside"],
            cwd=capture.ROOT,
            env={"PATH": "/usr/bin:/bin"},
            stdin=subprocess.DEVNULL,
            timeout=160,
        )
    )
    if before != sources():
        raise RuntimeError("Inputs changed")
    with OUT.open("x") as f:
        json.dump({"sources": before, "record": data}, f, separators=(",", ":"))
    print(digest(OUT.read_bytes()))


if __name__ == "__main__":
    if sys.argv[1:] == ["--inside"]:
        print(json.dumps(record()))
    elif sys.argv[1:] == ["--run"]:
        run()
    else:
        raise SystemExit("Use --run")
