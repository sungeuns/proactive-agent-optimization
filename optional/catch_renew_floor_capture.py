"""Opt-in lab run, creates new evidence only. Never targets a running shop."""

import json
import subprocess
import sys
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = "optional/catch_renew_floor_run.sh"
FILES = [SCRIPT, "research/catch-renew-floor-plan.ko.md"] + [
    "optional/" + x
    for x in (
        "catch_renew_floor_capture.py",
        "catch_renew_floor_live.py",
        "catch_renew_dispatch.php",
        "catch_renew_crossing_woo_live.py",
        "catch_renew_crossing_woo.php",
        "catch_renew_shelfstart_woo.php",
        "catch_renew_shelfstart_woo_live.py",
        "woo/bootstrap.php",
        "woo/quote_http.py",
        "woo/runtime.py",
        "woo/turns_batch.php",
        "woo/patch.php",
        "native_display.py",
    )
]


def sources():
    return {name: sha256((ROOT / name).read_bytes()).hexdigest() for name in FILES}


def path(mode):
    if mode not in ("first", "repeat"):
        raise ValueError("Use first or repeat")
    return ROOT / f"results/measured/catch-renew-floor-{mode}.json"


def capture(mode):
    output = path(mode)
    if output.exists():
        raise FileExistsError(output)
    before = sources()
    data = json.loads(
        subprocess.check_output(
            ["sh", SCRIPT, mode],
            cwd=ROOT,
            env={"PATH": "/usr/bin:/bin"},
            stdin=subprocess.DEVNULL,
            timeout=510,
        )
    )
    if before != sources():
        raise RuntimeError("Lab sources changed")
    with output.open("x", encoding="utf-8") as handle:
        json.dump(
            {"sources": before, "mode": mode, "shop": data},
            handle,
            separators=(",", ":"),
        )
    print(mode, sha256(output.read_bytes()).hexdigest(), flush=True)


if __name__ == "__main__":
    capture(*sys.argv[1:])
