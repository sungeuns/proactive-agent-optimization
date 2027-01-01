"""An explicit fresh lab run never attaches to a site or to a user database."""

import json
import subprocess
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = "optional/catch_renew_crossing_woo_run.sh"
FILES = (
    SCRIPT,
    "optional/catch_renew_livecross_store_live.py",
    "optional/catch_renew_livecross_store_capture.py",
    "optional/catch_renew_livecross_store_cases.py",
    "optional/catch_renew_livecross_store.php",
    "optional/catch_renew_shelfstart_woo.php",
    "optional/woo/bootstrap.php",
    "optional/woo/runtime.py",
    "optional/woo/patch.php",
    "research/catch-renew-livecross-store-plan.ko.md",
)
OUT = ROOT / "results/measured/catch-renew-livecross-store.json"


def sources():
    return {p: sha256((ROOT / p).read_bytes()).hexdigest() for p in FILES}


def measure(probe=False):
    before = sources()
    old = "optional.catch_renew_crossing_woo_live"
    script = (ROOT / SCRIPT).read_text()
    if script.count(old) != 1:
        raise ValueError("Unknown isolation command")
    invocation = script.replace(old, "optional.catch_renew_livecross_store_live")
    records = json.loads(
        subprocess.check_output(
            ["/bin/sh", "-c", invocation, SCRIPT, "--probe" if probe else "--run"],
            cwd=ROOT,
            env={"PATH": "/usr/bin:/bin"},
            timeout=400,
            stdin=subprocess.DEVNULL,
        )
    )
    if sources() != before:
        raise ValueError("Source changed during trial")
    return {"sources": before, "sessions": records}


def record(doc):
    raw = (json.dumps(doc, separators=(",", ":")) + "\n").encode()
    with OUT.open("xb") as target:
        target.write(raw)
    return sha256(raw).hexdigest()
