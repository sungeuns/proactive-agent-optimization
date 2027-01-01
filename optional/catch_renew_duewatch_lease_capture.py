"""Capture only in a fresh isolated namespace. Keep records immutable."""

import json
import subprocess
import sys
from hashlib import sha256

from .catch_renew_duewatch_capture import ROOT, SCRIPT

FILES = [
    "optional/catch_renew_duewatch_lease_live.py",
    "optional/catch_renew_duewatch_lease_capture.py",
    "research/catch-renew-duewatch-lease-plan.ko.md",
    "tools/offerwatch_renew_duewatch_lease.py",
    "tools/offerwatch_renew_duewatch.py",
    "tools/offerwatch_renew_rechecktime.py",
    "tools/offerwatch_renew_rechecktime_agent.py",
    "optional/native_display.py",
    SCRIPT,
]
OUT = ROOT / "results/measured/catch-renew-duewatch-lease.json"


def sources():
    return {k: sha256((ROOT / k).read_bytes()).hexdigest() for k in FILES}


def main():
    if sys.argv[1:] != ["--capture"] or OUT.exists():
        raise ValueError("fresh --capture only")
    before = sources()
    script = (
        (ROOT / SCRIPT)
        .read_text()
        .replace(
            "optional.catch_renew_mirror_live",
            "optional.catch_renew_duewatch_lease_live",
        )
    )
    data = json.loads(
        subprocess.check_output(
            ["sh", "-c", script, SCRIPT],
            cwd=ROOT,
            env={"PATH": "/usr/bin:/bin"},
            stdin=subprocess.DEVNULL,
            timeout=120,
        )
    )
    if before != sources():
        raise ValueError("source changed")
    with OUT.open("x") as out:
        json.dump({"sources": before, **data}, out, separators=(",", ":"))
    print(sha256(OUT.read_bytes()).hexdigest())


if __name__ == "__main__":
    main()
