"""Explicit capture only. The ordinary verifier never starts native processes."""

import json
import subprocess
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/measured/catch-renew-readycast-screen.json"
FILES = [
    "optional/native_display.py",
    "optional/catch_renew_readycast_screen_live.py",
    "optional/catch_renew_readycast_screen_capture.py",
    "research/catch-renew-readycast-screen-plan.ko.md",
]


def sources():
    return {k: sha256((ROOT / k).read_bytes()).hexdigest() for k in FILES}


def command(smoke=False):
    return [
        "/usr/bin/bwrap",
        "--unshare-all",
        "--die-with-parent",
        "--new-session",
        "--clearenv",
        "--ro-bind",
        "/usr",
        "/usr",
        "--symlink",
        "usr/bin",
        "/bin",
        "--symlink",
        "usr/sbin",
        "/sbin",
        "--symlink",
        "usr/lib",
        "/lib",
        "--symlink",
        "usr/lib64",
        "/lib64",
        "--ro-bind",
        "/etc",
        "/etc",
        "--ro-bind",
        "optional",
        "/lab/optional",
        "--ro-bind",
        "artifacts/native-tools",
        "/lab/artifacts/native-tools",
        "--dev",
        "/dev",
        "--proc",
        "/proc",
        "--tmpfs",
        "/tmp",
        "--dir",
        "/tmp/.X11-unix",
        "--setenv",
        "HOME",
        "/tmp",
        "--tmpfs",
        "/usr/share/glvnd/egl_vendor.d",
        "--ro-bind",
        "/usr/share/glvnd/egl_vendor.d/50_mesa.json",
        "/usr/share/glvnd/egl_vendor.d/50_mesa.json",
        "--setenv",
        "PATH",
        "/usr/bin:/bin",
        "--setenv",
        "LANG",
        "C.UTF-8",
        "--chdir",
        "/lab",
        "/usr/bin/python3",
        "-B",
        "-m",
        "optional.catch_renew_readycast_screen_live",
        *(["--smoke"] if smoke else []),
    ]


def measure(smoke=False):
    before = sources()
    result = json.loads(
        subprocess.check_output(
            command(smoke),
            cwd=ROOT,
            env={"PATH": "/usr/bin:/bin"},
            stdin=subprocess.DEVNULL,
            timeout=120,
        )
    )
    if before != sources():
        raise ValueError("capture source changed")
    return {"sources": before, **result}


def record(doc):
    raw = (json.dumps(doc, separators=(",", ":")) + "\n").encode()
    with OUT.open("xb") as f:
        f.write(raw)
    return sha256(raw).hexdigest()
