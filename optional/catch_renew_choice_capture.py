"""Run only with loopback in a fresh namespace. Never replace existing records."""

import json
import subprocess
from hashlib import sha256

from .catch_renew_floor_capture import FILES as PRIOR
from .catch_renew_floor_capture import ROOT

SCRIPT = "optional/catch_renew_crossing_woo_run.sh"
FILES = [
    SCRIPT,
    "research/catch-renew-choice-plan.ko.md",
    "optional/catch_renew_choice_capture.py",
    "optional/catch_renew_choice_live.py",
] + PRIOR[4:]
OUT = ROOT / "results/measured/catch-renew-choice-woo.json"


def sources():
    return {p: sha256((ROOT / p).read_bytes()).hexdigest() for p in FILES}


def capture():
    if OUT.exists():
        raise FileExistsError(OUT)
    before = sources()
    script = (
        (ROOT / SCRIPT)
        .read_text()
        .replace(
            "optional.catch_renew_crossing_woo_live", "optional.catch_renew_choice_live"
        )
    )
    data = json.loads(
        subprocess.check_output(
            ["sh", "-c", script, SCRIPT, "--run"],
            cwd=ROOT,
            env={"PATH": "/usr/bin:/bin"},
            stdin=subprocess.DEVNULL,
            timeout=410,
        )
    )
    if sources() != before:
        raise RuntimeError("Lab sources changed")
    with OUT.open("x") as f:
        json.dump({"sources": before, **data}, f, separators=(",", ":"))
    print(sha256(OUT.read_bytes()).hexdigest())


if __name__ == "__main__":
    capture()
