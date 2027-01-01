"""Run a fresh disposable store for the ordering sensitivity test."""

import json
import subprocess

from . import catch_renew_floor_capture as cap
from .catch_renew_dispatch import need, sha

OUT = cap.ROOT / "results/measured/catch-renew-floor-bands-raw.json"
SCRIPT = "optional/catch_renew_floor_bands_run.sh"


def sources():
    extra = [
        SCRIPT,
        "optional/catch_renew_floor_bands_live.py",
        "optional/catch_renew_floor_bands_capture.py",
        "research/catch-renew-floor-bands-plan.ko.md",
    ]
    return cap.sources() | {f: sha((cap.ROOT / f).read_bytes()) for f in extra}


def run():
    before = sources()
    need(not OUT.exists())
    data = subprocess.check_output(
        ["sh", SCRIPT, "bands"],
        stdin=subprocess.DEVNULL,
        env={"PATH": "/usr/bin:/bin"},
        cwd=cap.ROOT,
        timeout=280,
    )
    need(sources() == before)
    with OUT.open("x") as file:
        json.dump(
            {"sources": before, "shop": json.loads(data)}, file, separators=(",", ":")
        )
    print(sha(OUT.read_bytes()))


if __name__ == "__main__":
    run()
