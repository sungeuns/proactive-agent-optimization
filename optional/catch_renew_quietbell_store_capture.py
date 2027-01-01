"""Explicit private lab run. No external installation, desktop or network is used."""

import json
import subprocess
import sys
from hashlib import sha256

from . import catch_renew_livecross_store_capture as prior

ROOT = prior.ROOT
SCRIPT = prior.SCRIPT
FILES = [p for p in prior.FILES if not p.startswith("research/")] + [
    "optional/catch_renew_quietbell_store.php",
    "optional/catch_renew_quietbell_store_cases.py",
    "optional/catch_renew_quietbell_store_live.py",
    "optional/catch_renew_quietbell_store_capture.py",
    "research/catch-renew-quietbell-store-plan.ko.md",
]
OUT = ROOT / "results/measured/catch-renew-quietbell-store.json"


def sources():
    return {p: sha256((ROOT / p).read_bytes()).hexdigest() for p in FILES}


def measure(probe=False):
    before = sources()
    old = "optional.catch_renew_crossing_woo_live"
    script = (ROOT / SCRIPT).read_text()
    if script.count(old) != 1:
        raise ValueError("Unknown private runner")
    args = [
        "/bin/sh",
        "-c",
        script.replace(old, "optional.catch_renew_quietbell_store_live"),
        SCRIPT,
        "--probe" if probe else "--run",
    ]
    session = json.loads(
        subprocess.check_output(
            args,
            cwd=ROOT,
            env={"PATH": "/usr/bin:/bin"},
            timeout=260,
            stdin=subprocess.DEVNULL,
        )
    )
    if before != sources():
        raise RuntimeError("inputs changed")
    return {"sources": before, "session": session}


def main():
    if sys.argv[1:] == ["--probe"]:
        print(measure(True)["session"]["end"])
        return
    if sys.argv[1:] != ["--capture"] or OUT.exists():
        raise ValueError("explicit capture to an empty target required")
    raw = (json.dumps(measure(), separators=(",", ":")) + "\n").encode()
    with OUT.open("xb") as target:
        target.write(raw)
    print(sha256(raw).hexdigest())


if __name__ == "__main__":
    main()
