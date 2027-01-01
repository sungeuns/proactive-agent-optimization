"""Explicit lab invocation, detached from the user's store, desktop and agent."""

import json
import subprocess
import sys
from hashlib import sha256

from .catch_renew_wave_capture import FILES as PARENT
from .catch_renew_wave_capture import ROOT

SCRIPT = "optional/catch_renew_mirror_run.sh"
FILES = [
    "optional/catch_renew_gather_lag_capture.py",
    "optional/catch_renew_gather_lag_live.py",
    "research/catch-renew-gather-lag-plan.ko.md",
    "results/measured/catch-renew-gather-delay.json",
    "research/catch-renew-gather-plan.ko.md",
    "optional/catch_renew_gather_live.py",
    "optional/catch_renew_gather_cases.py",
    "optional/catch_renew_gather.php",
    "optional/catch_renew_gather_capture.py",
    "optional/catch_renew_wave_capture.py",
] + PARENT


def sources():
    return {p: sha256((ROOT / p).read_bytes()).hexdigest() for p in FILES}


def path(mode):
    if mode not in ("first", "repeat", "smoke"):
        raise ValueError(mode)
    return ROOT / f"results/measured/catch-renew-gather-lag-{mode}.json"


def capture(mode):
    target = path(mode)
    if target.exists():
        raise FileExistsError(target)
    before = sources()
    script = (
        (ROOT / SCRIPT)
        .read_text()
        .replace(
            "optional.catch_renew_mirror_live", "optional.catch_renew_gather_lag_live"
        )
    )
    data = json.loads(
        subprocess.check_output(
            ["sh", "-c", script, SCRIPT, mode],
            cwd=ROOT,
            env={"PATH": "/usr/bin:/bin"},
            stdin=subprocess.DEVNULL,
            timeout=490,
        )
    )
    if mode == "smoke":
        return
    if before != sources():
        raise RuntimeError("inputs changed")
    with target.open("x") as f:
        json.dump(
            {"sources": before, "mode": mode, "shop": data}, f, separators=(",", ":")
        )
    print(mode, sha256(target.read_bytes()).hexdigest(), flush=True)


if __name__ == "__main__":
    for mode in sys.argv[1:]:
        capture(mode)
