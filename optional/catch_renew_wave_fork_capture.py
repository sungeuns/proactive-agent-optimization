"""Capture only the network-isolated, ephemeral Woo guest experiment."""

import json
import subprocess
import sys
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/measured/catch-renew-wave-fork.json"
SCRIPT = "optional/catch_renew_wave_fork_run.sh"
FILES = (
    SCRIPT,
    "research/catch-renew-wave-fork-plan.ko.md",
    "optional/catch_renew_wave_fork_capture.py",
    "optional/catch_renew_wave_fork_live.py",
    "optional/catch_renew_wave_fork.php",
    "optional/catch_renew_finishline_native_live.py",
    "optional/catch_renew_finishline_native.php",
    "optional/catch_renew_finishline_native_state_live.py",
    "optional/catch_renew_shelfstart_woo.php",
    "optional/catch_renew_shelfstart_woo_live.py",
    "optional/woo/runtime.py",
    "optional/woo/patch.php",
    "optional/woo/bootstrap.php",
)


def sources():
    return {k: sha256((ROOT / k).read_bytes()).hexdigest() for k in FILES}


def capture():
    if OUT.exists():
        raise FileExistsError(OUT)
    before = sources()
    raw = subprocess.check_output(
        ["sh", SCRIPT, "--run"],
        timeout=215,
        env={"PATH": "/usr/bin:/bin"},
        stdin=subprocess.DEVNULL,
        cwd=ROOT,
    )
    record = {"sources": before, "shop": json.loads(raw)}
    if before != sources():
        raise RuntimeError("Inputs changed during capture")
    with OUT.open("x") as f:
        json.dump(record, f, separators=(",", ":"))
    print(sha256(OUT.read_bytes()).hexdigest())


if __name__ == "__main__":
    if sys.argv[1:] != ["--run"]:
        raise SystemExit("Use --run for two disposable local stores")
    capture()
