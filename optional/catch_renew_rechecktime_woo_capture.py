"""Run two offline disposable shops, never a configured WordPress installation."""

import json
import subprocess
import sys
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = "optional/catch_renew_crossing_woo_run.sh"
STEM = "catch-renew-rechecktime-woo"
OUT = ROOT / "results/measured" / (STEM + ".json")
FILES = [
    SCRIPT,
    "research/catch-renew-rechecktime-woo-plan.ko.md",
    "optional/catch_renew_rechecktime_woo_cases.py",
    "optional/catch_renew_rechecktime_woo_capture.py",
    "optional/catch_renew_rechecktime_woo_live.py",
    "optional/catch_renew_rechecktime_woo_lab.php",
    "tools/offerwatch_renew_rechecktime_woo.php",
    "optional/catch_renew_clerk_live.py",
    "optional/catch_renew_clerk.php",
    "optional/catch_renew_shelfstart_woo.php",
    "optional/catch_renew_shelfstart_woo_live.py",
    "optional/meter_probe.py",
    "optional/woo/runtime.py",
    "optional/woo/bootstrap.php",
    "optional/woo/patch.php",
]


def sources():
    return {s: sha256((ROOT / s).read_bytes()).hexdigest() for s in FILES}


def run(probe):
    if not probe and OUT.exists():
        raise FileExistsError(OUT)
    before = sources()
    script = (
        (ROOT / SCRIPT)
        .read_text()
        .replace(
            "optional.catch_renew_crossing_woo_live",
            "optional.catch_renew_rechecktime_woo_live",
        )
    )
    shops = []
    for mode in ["probe"] if probe else ["first", "repeat"]:
        shop = json.loads(
            subprocess.check_output(
                ["sh", "-c", script, SCRIPT, mode],
                cwd=ROOT,
                env={"PATH": "/usr/bin:/bin"},
                stdin=subprocess.DEVNULL,
                timeout=230,
            )
        )
        shops.append(shop)
        if probe:
            print(
                shop["controls"],
                shop["samples"][0]["probe"],
                [c["receipt"] for c in shop["samples"][0]["carts"]],
            )
            return
    if before != sources():
        raise RuntimeError("Inputs changed")
    with OUT.open("x") as f:
        json.dump({"sources": before, "shops": shops}, f, separators=(",", ":"))
    print(sha256(OUT.read_bytes()).hexdigest())


if __name__ == "__main__":
    if sys.argv[1:] not in (["--probe"], ["--run"]):
        raise SystemExit("Use --probe or --run")
    run(sys.argv[1] == "--probe")
