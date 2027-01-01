"""Fresh, separate capture for concurrent intake and one serial cart worker."""

import json
import subprocess
from hashlib import sha256

from . import catch_renew_rateshift_capture as prior

SCRIPT = "optional/catch_renew_rateshift_start_run.sh"
OUT = prior.path("first").with_name("catch-renew-rateshift-start-raw.json")


def sources():
    return prior.sources() | {
        k: sha256((prior.ROOT / k).read_bytes()).hexdigest()
        for k in (
            SCRIPT,
            "research/catch-renew-rateshift-start-plan.ko.md",
            "optional/catch_renew_rateshift_start_live.py",
            "optional/catch_renew_rateshift_start_capture.py",
        )
    }


if __name__ == "__main__":
    if OUT.exists():
        raise FileExistsError(OUT)
    before = sources()
    run = json.loads(
        subprocess.check_output(
            ["sh", SCRIPT],
            cwd=prior.ROOT,
            env={"PATH": "/usr/bin:/bin"},
            stdin=subprocess.DEVNULL,
            timeout=510,
        )
    )
    if sources() != before:
        raise ValueError("Changed source")
    with OUT.open("x", encoding="utf-8") as dest:
        json.dump({"sources": before, "shop": run}, dest, separators=(",", ":"))
    print(sha256(OUT.read_bytes()).hexdigest())
