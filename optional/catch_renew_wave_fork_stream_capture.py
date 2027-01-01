"""Repeat in new stores with a per-result receiving pipe."""

import json
import subprocess
import sys

from . import catch_renew_wave_fork_capture as base

OUT = base.OUT.with_name("catch-renew-wave-fork-stream.json")
FILES = (
    "optional/catch_renew_wave_fork_stream_capture.py",
    "optional/catch_renew_wave_fork_stream_live.py",
    "research/catch-renew-wave-fork-stream-plan.ko.md",
)


def sources():
    return base.sources() | {
        k: base.sha256((base.ROOT / k).read_bytes()).hexdigest() for k in FILES
    }


def capture():
    if OUT.exists():
        raise FileExistsError(OUT)
    before = sources()
    script = (base.ROOT / base.SCRIPT).read_text()
    marker = "optional.catch_renew_wave_fork_live"
    if script.count(marker) != 1:
        raise ValueError("Unexpected wrapper")
    raw = subprocess.check_output(
        [
            "sh",
            "-c",
            script.replace(marker, "optional.catch_renew_wave_fork_stream_live"),
            base.SCRIPT,
            "--run",
        ],
        timeout=215,
        env={"PATH": "/usr/bin:/bin"},
        stdin=subprocess.DEVNULL,
        cwd=base.ROOT,
    )
    record = {"sources": before, "shop": json.loads(raw)}
    if before != sources():
        raise RuntimeError("Inputs changed")
    with OUT.open("x") as f:
        json.dump(record, f, separators=(",", ":"))
    print(base.sha256(OUT.read_bytes()).hexdigest())


if __name__ == "__main__":
    if sys.argv[1:] != ["--run"]:
        raise SystemExit("Use --run for isolated study")
    capture()
