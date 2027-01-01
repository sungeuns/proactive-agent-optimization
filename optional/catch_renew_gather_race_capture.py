"""Record synchronized writes from one guarded, isolated lab invocation."""

import json
import subprocess
import sys
from hashlib import sha256

from .catch_renew_wave_capture import FILES as BASE
from .catch_renew_wave_capture import ROOT

SCRIPT = "optional/catch_renew_crossing_woo_run.sh"
OUT = ROOT / "results/measured/catch-renew-gather-race.json"
FILES = [
    SCRIPT,
    "research/catch-renew-gather-race-plan.ko.md",
    "optional/catch_renew_gather_race.php",
    "optional/catch_renew_gather_race_capture.py",
    "optional/catch_renew_gather_race_live.py",
    "optional/catch_renew_wave_capture.py",
    *BASE,
]


def sources():
    return {p: sha256((ROOT / p).read_bytes()).hexdigest() for p in FILES}


def capture(probe):
    if not probe and OUT.exists():
        raise FileExistsError(OUT)
    before = sources()
    script = (
        (ROOT / SCRIPT)
        .read_text()
        .replace(
            "optional.catch_renew_crossing_woo_live",
            "optional.catch_renew_gather_race_live",
        )
    )
    records = json.loads(
        subprocess.check_output(
            ["sh", "-c", script, SCRIPT, "--probe" if probe else "--run"],
            cwd=ROOT,
            env={"PATH": "/usr/bin:/bin"},
            stdin=subprocess.DEVNULL,
            timeout=330,
        )
    )
    if before != sources():
        raise RuntimeError("Input drift")
    if probe:
        for row in records[0]["cases"]:
            keys = row["skus"]
            print(
                row["scene"],
                [row["read"]["rows"][k] for k in (keys[0], keys[-1])],
                row["last"],
            )
        return
    with OUT.open("x") as f:
        json.dump({"sources": before, "records": records}, f, separators=(",", ":"))
    print(sha256(OUT.read_bytes()).hexdigest())


if __name__ == "__main__":
    if sys.argv[1:] not in (["--probe"], ["--run"]):
        raise SystemExit("Use --probe or --run")
    capture(sys.argv[1] == "--probe")
