"""Opt-in lab run, creates new evidence only. Never targets a running shop."""

import json
import subprocess
import sys
from hashlib import sha256
from pathlib import Path

from . import catch_renew_floor_capture as previous

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = "optional/catch_renew_relaycart_run.sh"
FILES = previous.FILES[2:] + [
    SCRIPT,
    "research/catch-renew-relaycart-plan.ko.md",
    "optional/catch_renew_relaycart_capture.py",
    "optional/catch_renew_relaycart_live.py",
    "optional/catch_renew_relaycart.php",
    "tools/offerwatch_renew_relaycart.py",
]


def sources():
    return {name: sha256((ROOT / name).read_bytes()).hexdigest() for name in FILES}


def path(mode):
    if mode not in ("first", "repeat"):
        raise ValueError("Use first or repeat")
    return ROOT / f"results/measured/catch-renew-relaycart-{mode}.json"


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
