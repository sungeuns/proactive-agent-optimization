"""Launch only the pinned local web_fetch tool, with a disposable loopback network."""

import json
import os
from pathlib import Path

from .skill_openclaw import VERSION, installed

WORKER = Path(__file__).resolve().with_name("markup-channel-openclaw.cjs")


def command():
    package = installed("openclaw").parent
    metadata = json.loads((package / "package.json").read_bytes())
    if metadata.get("name") != "openclaw" or metadata.get("version") != VERSION:
        raise SystemExit("Expected the tested local OpenClaw release")
    # The host supplies only the synthetic HTML stream and a read-only runtime.
    # OpenClaw may spill long outputs. Its entire workspace lives in private tmpfs.
    return [
        installed("bwrap"),
        "--die-with-parent",
        "--new-session",
        "--unshare-net",
        "--unshare-pid",
        "--unshare-ipc",
        "--clearenv",
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--tmpfs",
        "/tmp",
        "--ro-bind",
        "/usr",
        "/usr",
        "--symlink",
        "usr/lib",
        "/lib",
        "--symlink",
        "usr/lib64",
        "/lib64",
        "--symlink",
        "usr/bin",
        "/bin",
        "--ro-bind",
        installed("node"),
        "/lab/node",
        "--ro-bind",
        package,
        "/lab/openclaw",
        "--ro-bind",
        WORKER,
        "/lab/worker.cjs",
        "--dir",
        "/tmp/home",
        "--dir",
        "/tmp/workspace",
        "--chdir",
        "/tmp/workspace",
        "--setenv",
        "HOME",
        "/tmp/home",
        "--setenv",
        "PATH",
        "/lab:/usr/bin",
        "--setenv",
        "LANG",
        "C.UTF-8",
        "--setenv",
        "OPENCLAW_STATE_DIR",
        "/tmp/state",
        "--setenv",
        "OPENCLAW_CONFIG_PATH",
        "/tmp/config.json",
        "--",
        "/lab/node",
        "/lab/worker.cjs",
    ]


def main():
    args = command()
    os.execve(args[0], args, {})


if __name__ == "__main__":
    main()
