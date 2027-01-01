"""Run Chromium in an ephemeral namespace, disconnected from the desktop and network."""

import json
import subprocess
from hashlib import sha256
from pathlib import Path

from .receipt_browser import installed

ROOT = Path(__file__).resolve().parents[1]
HELPER = Path(__file__).with_name("catch_renew_firstrecall_notify.js")
SCRIPT = Path(__file__).with_suffix(".cjs")
PLAN = ROOT / "research/catch-renew-firstrecall-notify-plan.ko.md"


def pins():
    return {
        str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest()
        for p in (HELPER, SCRIPT, PLAN, Path(__file__))
    }


def measure():
    before = pins()
    pw = installed("openclaw").parent / "node_modules/playwright-core"
    paths = [
        ("/usr", "/usr"),
        (installed("node"), "/lab/node"),
        (pw, "/lab/pw"),
        (pw.parent / "acorn", "/lab/node_modules/acorn"),
        (
            Path.home() / ".cache/ms-playwright/chromium-1243/chrome-linux64",
            "/lab/chrome",
        ),
        (HELPER, "/lab/recall.js"),
        (SCRIPT, "/lab/run.cjs"),
    ]
    cmd = [
        installed("bwrap"),
        "--die-with-parent",
        "--new-session",
        "--unshare-net",
        "--unshare-ipc",
        "--unshare-pid",
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--tmpfs",
        "/tmp",
        "--symlink",
        "usr/lib",
        "/lib",
        "--symlink",
        "usr/lib64",
        "/lib64",
        "--symlink",
        "usr/bin",
        "/bin",
    ]
    for src, dst in paths:
        cmd.extend(["--ro-bind", src, dst])
    cmd.extend(
        [
            "--chdir",
            "/tmp",
            "--clearenv",
            "--setenv",
            "HOME",
            "/tmp",
            "--setenv",
            "PATH",
            "/usr/bin",
            "--setenv",
            "LANG",
            "C.UTF-8",
            "--",
            "/lab/node",
            "/lab/run.cjs",
        ]
    )
    result = json.loads(
        subprocess.check_output(cmd, env={}, stdin=subprocess.DEVNULL, timeout=145)
    )
    if pins() != before:
        raise ValueError("files changed")
    return {"sources": before, **result}


if __name__ == "__main__":
    print(json.dumps(measure(), indent=2))
