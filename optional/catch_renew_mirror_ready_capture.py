"""Opt-in lab run, creates new evidence only. Never targets a running shop."""

import json
import subprocess
import sys
from hashlib import sha256
from pathlib import Path

from . import catch_renew_mirror_capture as previous

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = previous.SCRIPT
FILES = previous.FILES + [
    "research/catch-renew-mirror-ready-plan.ko.md",
    "optional/catch_renew_mirror_ready_capture.py",
    "optional/catch_renew_mirror_ready_live.py",
]


def sources():
    app = ROOT / "artifacts" / "OfferWatch-CartChecks.pyz"
    if not app.exists():
        app = ROOT / app.name
    return {app.name: sha256(app.read_bytes()).hexdigest()} | {
        name: sha256((ROOT / name).read_bytes()).hexdigest() for name in FILES
    }


def path(mode):
    if mode not in ("first", "repeat"):
        raise ValueError("Use first or repeat")
    return ROOT / f"results/measured/catch-renew-mirror-ready-{mode}.json"


def capture(mode):
    output = path(mode)
    if output.exists():
        raise FileExistsError(output)
    before = sources()
    data = json.loads(
        subprocess.check_output(
            [
                "sh",
                "-c",
                (ROOT / SCRIPT)
                .read_text()
                .replace(
                    "optional.catch_renew_mirror_live",
                    "optional.catch_renew_mirror_ready_live",
                ),
                SCRIPT,
                mode,
            ],
            cwd=ROOT,
            env={"PATH": "/usr/bin:/bin"},
            stdin=subprocess.DEVNULL,
            timeout=510,
        )
    )
    if before != sources():
        raise RuntimeError("Lab sources changed")
    with output.open("x", encoding="utf-8") as handle:
        json.dump(
            {"sources": before, "mode": mode, "shop": data},
            handle,
            separators=(",", ":"),
        )
    print(mode, sha256(output.read_bytes()).hexdigest(), flush=True)


if __name__ == "__main__":
    capture(*sys.argv[1:])
