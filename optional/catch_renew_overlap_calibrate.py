"""Post-study controls for a Dunst queue count painted inside the visible panel.

Run only in the original offline display isolation. The inner process cannot
read the measured evidence or any of its observed labels. Two new desktops use
different waiting texts and reverse orders for the foregrounds. Retain every
new control and require exact hash matches; never repeat the measured trials.
"""

import hashlib
import json
import os
import subprocess
import sys

from optional import native_display as nd
from optional.catch_renew_overlap_live import (
    BODIES,
    CONFIG,
    OUT,
    ROOT,
    get_queue,
    notify,
    private,
    require,
)

TRIAL_SHA = "48584808fa900985ea0b4ee364a89314d317286bb968333f256b16c9fc45b0fc"


def calibrate():
    private()
    require(os.getpid() == 1 or os.getppid() == 1)
    nd.CONFIG = CONFIG
    sets = []
    for index in (0, 1):
        with nd.desktop() as s:
            blank = s.stable()
            rows = []
            for name in list(BODIES)[:: 1 if not index else -1]:
                ref = notify(s.notify, "Independent", name, None, 10000)
                pending = []
                for depth in range(4):
                    if depth:
                        waiting = "wrongB" if index else "wrongA"
                        pending.append(
                            notify(s.notify, f"Waiting{depth}", waiting, None, 10000)
                        )
                    h = s.stable(blank)
                    q = get_queue(s)
                    require(q == [0, 1, depth])
                    rows.append([name, q, h])
                for item in reversed(pending):
                    s.close(item)
                s.close(ref)
                require(s.stable() == blank)
            sets.append({"blank": blank, "controls": rows})
    return sets


def capture():
    original = OUT.read_bytes()
    require(hashlib.sha256(original).hexdigest() == TRIAL_SHA)
    names = [
        "optional/catch_renew_overlap_live.py",
        "optional/catch_renew_overlap_calibrate.py",
        "optional/catch_renew_clear_live.py",
        "optional/native_display.py",
    ]
    t = "artifacts/native-tools/tool/usr/bin/"
    binaries = [t + "Xvfb", t + "dunst"]
    paths = names + binaries
    cmd = [
        "bwrap",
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
        "--dev",
        "/dev",
        "--proc",
        "/proc",
        "--tmpfs",
        "/tmp",
        "--dir",
        "/tmp/.X11-unix",
        "--tmpfs",
        "/usr/share/glvnd/egl_vendor.d",
        "--ro-bind",
        "/usr/share/glvnd/egl_vendor.d/50_mesa.json",
        "/usr/share/glvnd/egl_vendor.d/50_mesa.json",
    ]
    for name in paths:
        cmd.extend(["--ro-bind", str(ROOT / name), "/lab/" + name])
    cmd.extend(
        [
            "--setenv",
            "HOME",
            "/tmp",
            "--setenv",
            "LANG",
            "C.UTF-8",
            "--setenv",
            "PATH",
            "/usr/bin:/bin",
            "--setenv",
            "OVERLAP_PRIVATE",
            "yes",
            "--chdir",
            "/lab",
            "/usr/bin/python3",
            "-B",
            "-m",
            "optional.catch_renew_overlap_calibrate",
            "--inside",
        ]
    )
    raw = subprocess.run(cmd, check=True, stdout=subprocess.PIPE, timeout=430).stdout
    controls = json.loads(raw)
    report = json.loads(original)
    require(
        original
        == (json.dumps(report, sort_keys=True, separators=(",", ":")) + "\n").encode()
    )
    report["supplement"] = {
        "trial_sha": TRIAL_SHA,
        "script": hashlib.sha256(
            (ROOT / "optional/catch_renew_overlap_calibrate.py").read_bytes()
        ).hexdigest(),
        "sets": controls,
    }
    blob = (json.dumps(report, sort_keys=True, separators=(",", ":")) + "\n").encode()
    require(OUT.read_bytes() == original)
    OUT.write_bytes(blob)
    print(hashlib.sha256(blob).hexdigest(), len(blob))


if __name__ == "__main__":
    if sys.argv[1:] == ["--inside"]:
        print(json.dumps(calibrate()))
    elif sys.argv[1:] == ["--capture"]:
        capture()
    else:
        raise SystemExit("Use --capture only on the pinned original observations")
