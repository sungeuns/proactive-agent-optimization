"""Explicit lab invocation, detached from the user's store, desktop and agent."""

import json
import subprocess
import sys
import tempfile
from hashlib import sha256

from .catch_renew_clock_capture import ROOT
from .catch_renew_resume_capture import FILES as PARENT

SCRIPT = "optional/catch_renew_mirror_run.sh"
FILES = [
    "research/catch-renew-keepsake-plan.ko.md",
    "tools/offerwatch_renew_keepsake.py",
    "tools/offerwatch_renew_resume_batch.py",
    "optional/catch_renew_keepsake_cases.py",
    "optional/catch_renew_keepsake_worker.py",
    "optional/catch_renew_keepsake_live.py",
    "optional/catch_renew_keepsake_capture.py",
] + PARENT


def sources():
    return {p: sha256((ROOT / p).read_bytes()).hexdigest() for p in FILES}


def path(mode):
    if mode not in ("first", "repeat", "smoke"):
        raise ValueError(mode)
    return ROOT / f"results/measured/catch-renew-keepsake-{mode}.json"


def capture(mode):
    target = path(mode)
    if target.exists():
        raise FileExistsError(target)
    before = sources()
    script = (
        (ROOT / SCRIPT)
        .read_text()
        .replace(
            "optional.catch_renew_mirror_live", "optional.catch_renew_keepsake_live"
        )
    )
    with tempfile.TemporaryDirectory(dir=ROOT / "artifacts") as disk:
        need = " --dev /dev"
        if script.count(need) != 1:
            raise ValueError("lab")
        script = script.replace(need, ' --bind "$OW_TEST_DISK" /saved' + need)
        data = json.loads(
            subprocess.check_output(
                ["sh", "-c", script, SCRIPT, mode],
                cwd=ROOT,
                env={"PATH": "/usr/bin:/bin", "OW_TEST_DISK": disk},
                stdin=subprocess.DEVNULL,
                timeout=650,
            )
        )
    if mode == "smoke":
        return
    if before != sources():
        raise RuntimeError("inputs changed")
    with target.open("x") as f:
        json.dump(
            {"sources": before, "mode": mode, "shop": data}, f, separators=(",", ":")
        )
    print(mode, sha256(target.read_bytes()).hexdigest(), flush=True)


if __name__ == "__main__":
    for mode in sys.argv[1:]:
        capture(mode)
