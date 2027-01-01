"""Explicit lab invocation, detached from the user's store, desktop and agent."""

import json
import subprocess
import sys
from hashlib import sha256

from .catch_renew_clock_capture import ROOT
from .catch_renew_pricecast_cases import RAW

SCRIPT = "optional/catch_renew_mirror_run.sh"
FILES = [
    "research/catch-renew-pricecast-plan.ko.md",
    "optional/catch_renew_pricecast_capture.py",
    "optional/catch_renew_pricecast_live.py",
    SCRIPT,
    RAW,
    "optional/catch_renew_pricecast_cases.py",
    "tools/offerwatch_renew_pricecast_stream.py",
    "tools/offerwatch_renew_pricecast.py",
    "tools/offerwatch_renew_freshgroup.py",
]


def sources():
    return {p: sha256((ROOT / p).read_bytes()).hexdigest() for p in FILES}


def path(mode):
    if mode not in ("first", "repeat"):
        raise ValueError(mode)
    return ROOT / f"results/measured/catch-renew-pricecast-{mode}.json"


def capture(mode):
    target = path(mode)
    if target.exists():
        raise FileExistsError(target)
    before = sources()
    script = (
        (ROOT / SCRIPT)
        .read_text()
        .replace(
            "optional.catch_renew_mirror_live",
            "optional.catch_renew_pricecast_live",
        )
    )
    script = script.replace("--chdir /lab", f"--ro-bind {RAW} /lab/{RAW} --chdir /lab")
    data = json.loads(
        subprocess.check_output(
            ["sh", "-c", script, SCRIPT, mode],
            cwd=ROOT,
            env={"PATH": "/usr/bin:/bin"},
            stdin=subprocess.DEVNULL,
            timeout=490,
        )
    )
    if before != sources():
        raise RuntimeError("inputs changed")
    with target.open("x") as f:
        json.dump(
            {"sources": before, "mode": mode, "runs": data}, f, separators=(",", ":")
        )
    print(mode, sha256(target.read_bytes()).hexdigest(), flush=True)


if __name__ == "__main__":
    for mode in sys.argv[1:]:
        capture(mode)
