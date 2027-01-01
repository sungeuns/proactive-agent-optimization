"""Run only an installed, pinned OpenClaw scheduler in a disposable worker."""

import hashlib
import json
import select
import shutil
from pathlib import Path

HASHES = {
    "service-BOs9W1Lz.mjs": "e1406ea1b87284633c16104a018d2b9d8cbe4d70d79de409b6ecd265a8d54d95",
    "gateway-scheduler-BlHe-vxP.mjs": "f24723a3c30eff07d4e75f14e698ac6dbf8181f4c37c7628b1817b20657aa7b4",
}


def command():
    package = Path(shutil.which("openclaw")).resolve().parent
    meta = json.loads((package / "package.json").read_bytes())
    if meta["name"] != "openclaw" or meta["version"] != "2026.12.12":
        raise ValueError("Expected pinned OpenClaw")
    for file, sha in HASHES.items():
        if hashlib.sha256((package / "dist" / file).read_bytes()).hexdigest() != sha:
            raise ValueError("Unexpected scheduler build")
    return [
        "bwrap",
        "--die-with-parent",
        "--unshare-net",
        "--unshare-pid",
        "--unshare-ipc",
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
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--tmpfs",
        "/tmp",
        "--ro-bind",
        shutil.which("node"),
        "/lab/node",
        "--ro-bind",
        str(package),
        "/lab/openclaw",
        "--ro-bind",
        str(Path(__file__).with_suffix(".cjs").resolve()),
        "/lab/service.cjs",
        "--chdir",
        "/tmp",
        "--clearenv",
        "--setenv",
        "HOME",
        "/tmp",
        "--setenv",
        "PATH",
        "/lab:/usr/bin",
        "--setenv",
        "LANG",
        "C.UTF-8",
        "--setenv",
        "OPENCLAW_STATE_DIR",
        "/tmp/wake-lab",
        "--",
        "/lab/node",
        "/lab/service.cjs",
    ]


def read(process):
    if not select.select([process.stdout], [], [], 25)[0]:
        raise TimeoutError("Local scheduler exceeded observation interval")
    return json.loads(process.stdout.readline())


def wake(process, at):
    process.stdin.write(str(at) + "\n")
    process.stdin.flush()
    row = read(process)
    if row["due"] != at or row["id"] != "lab-" + str(at):
        raise ValueError("Unexpected callback")
    return row


if __name__ == "__main__":
    from .native_trials import now
    from .woo.fresh_origin import process

    with process(command()) as child:
        print(read(child))
        for _ in range(3):
            print(wake(child, now() + 750))
