"""Use only the existing isolated WooCommerce lab launcher and local fixtures."""

import json
import subprocess
import sys
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/measured/catch-renew-dropboard-log.json"
SCRIPT = "optional/catch_renew_crossing_woo_run.sh"
FILES = [
    "optional/catch_renew_dropboard_log_capture.py",
    "optional/catch_renew_dropboard_log_live.py",
    "tools/offerwatch_renew_dropboard_log.php",
    "research/catch-renew-dropboard-log-plan.ko.md",
    SCRIPT,
    "tools/offerwatch_renew_dropboard_woo.php",
    "research/catch-renew-dropboard-woo-plan.ko.md",
    "optional/catch_renew_dropboard_woo_live.py",
    "optional/catch_renew_dropboard_woo_lab.php",
    "optional/catch_renew_dropboard_woo_capture.py",
    "optional/catch_renew_clerk_live.py",
    "optional/meter_probe.py",
    "optional/woo/runtime.py",
    "optional/woo/bootstrap.php",
    "optional/woo/patch.php",
]


def sources():
    return {name: sha256((ROOT / name).read_bytes()).hexdigest() for name in FILES}


def live():
    before = sources()
    script = (
        (ROOT / SCRIPT)
        .read_text()
        .replace(
            "optional.catch_renew_crossing_woo_live",
            "optional.catch_renew_dropboard_log_live",
        )
    )
    record = json.loads(
        subprocess.check_output(
            ["sh", "-c", script, SCRIPT],
            env={"PATH": "/usr/bin:/bin"},
            cwd=ROOT,
            stdin=subprocess.DEVNULL,
            timeout=360,
        )
    )
    if before != sources():
        raise RuntimeError("Lab changed during measurement")
    return {"sources": before, "shop": record}


if __name__ == "__main__":
    if sys.argv[1:] != ["--capture"] or OUT.exists():
        raise SystemExit("Capture requires --capture and no existing archive")
    with_data = live()
    raw = json.dumps(with_data, separators=(",", ":")).encode() + b"\n"
    with OUT.open("xb") as f:
        f.write(raw)
    print(sha256(raw).hexdigest())
