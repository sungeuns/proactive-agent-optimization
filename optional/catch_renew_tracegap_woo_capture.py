"""Record synchronized writes from one guarded, isolated lab invocation."""

import json
import subprocess
import sys
from hashlib import sha256

from .catch_renew_wave_capture import ROOT

SCRIPT = "optional/catch_renew_crossing_woo_run.sh"
OUT = ROOT / "results/measured/catch-renew-tracegap-woo.json"
FILES = [
    SCRIPT,
    "research/catch-renew-tracegap-woo-plan.ko.md",
    "optional/catch_renew_tracegap_woo_lab.php",
    "optional/catch_renew_tracegap_woo_cases.py",
    "tools/offerwatch_renew_tracegap_woo.php",
    "optional/catch_renew_clerk.php",
    "optional/catch_renew_tracegap_woo_capture.py",
    "optional/catch_renew_tracegap_woo_live.py",
    "optional/catch_renew_clerk_live.py",
    "optional/catch_renew_shelfstart_woo_live.py",
    "optional/catch_renew_shelfstart_woo.php",
    "optional/meter_probe.py",
    "optional/woo/runtime.py",
    "optional/woo/bootstrap.php",
    "optional/woo/patch.php",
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
            "optional.catch_renew_tracegap_woo_live",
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
        print(
            [
                (r["case"], [e["signal"] for e in r["calls"][0]["events"]])
                for r in records[0]["rows"]
            ]
        )
        return
    with OUT.open("x") as f:
        json.dump({"sources": before, "records": records}, f, separators=(",", ":"))
    print(sha256(OUT.read_bytes()).hexdigest())


if __name__ == "__main__":
    if sys.argv[1:] not in (["--probe"], ["--run"]):
        raise SystemExit("Use --probe or --run")
    capture(sys.argv[1] == "--probe")
