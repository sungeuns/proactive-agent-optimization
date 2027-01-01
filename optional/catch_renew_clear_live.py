"""Capture only preset synthetic terms inside a fresh offline bubblewrap sandbox."""

import hashlib
import json
import os
import subprocess
import sys
import time
from contextlib import ExitStack
from pathlib import Path

from optional import native_display as nd

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/measured/catch-renew-clear.json"
POLICIES = ("fixed", "remain", "margin", "close", "ready", "delayed")
SCENES = {"free": None, "early": 300, "tight": 950, "late": 1800, "return": 1800}
ASK, END, GUARD, MINIMUM, STOP = 100, 1600, 150, 1000, 4150
QUEUE_AT = (60, 210, 560, 1320, 1520, 1700, 1910, 2300, 4050)
PROBE = ROOT / "artifacts/native-tools/tool/usr/bin"


def require(value):
    if not value:
        raise RuntimeError("Inconsistent isolated trial")


def get_queue(s):
    prop = s.properties.GetAll(nd.COMMANDS, timeout=2)
    return [int(prop[k]) for k in ("paused", "displayedLength", "waitingLength")]


def timeout(policy, t):
    if t < ASK or t >= END or (policy == "ready" and t > END - GUARD - MINIMUM):
        return None
    if policy == "fixed":
        return 2050
    value = END - t - (GUARD if policy == "margin" else 0)
    return value if value > 0 else None


def close_time(policy):
    return (
        END - GUARD
        if policy in ("close", "ready")
        else END + 400
        if policy == "delayed"
        else None
    )


def sample(s, row, zero):
    start = nd.ms()
    image = s.pixels()
    stop = nd.ms()
    key = hashlib.sha256(image).hexdigest() if stop - start <= 4 else "read-gap"
    frames = row["frames"]
    if not frames or frames[-1][0] != key:
        frames.append([key, []])
    frames[-1][1].append(stop - zero)


def trial(screens, scene, index):
    rows = []
    ids = {}
    release = SCENES[scene]
    for lane, s in enumerate(screens):
        require(get_queue(s) == [0, 0, 0] and s.state() == "blank")
        if scene in ("early", "tight", "late"):
            s.pause(True)
        policy = POLICIES[(lane + index) % len(POLICIES)]
        rows.append(
            {
                "policy": policy,
                "sent": None,
                "close": None,
                "pause": None,
                "resume": None,
                "checks": [],
                "queue": [],
                "frames": [],
            }
        )
    zero = nd.ms() + 100

    def now():
        return nd.ms() - zero

    while True:
        for s, r in zip(screens, rows, strict=True):
            sample(s, r, zero)
        if min(row["frames"][-1][1][-1] for row in rows) >= STOP:
            break
        for lane, (s, r) in enumerate(zip(screens, rows, strict=True)):
            policy = r["policy"]
            if scene == "return" and not r["pause"] and now() >= 1250:
                start = now()
                s.pause(True)
                r["pause"] = [start, now()]
            if release and not r["resume"] and now() >= release:
                start = now()
                s.pause(False)
                r["resume"] = [start, now()]
            if not r["sent"] and timeout(policy, now()) is not None:
                ready = True
                if policy == "ready":
                    q = get_queue(s)
                    r["checks"].append([now(), *q])
                    ready = q == [0, 0, 0]
                start = now()
                ttl = timeout(policy, start)
                if ready and ttl is not None:
                    ids[lane] = s.send("woo_exact", timeout=ttl)
                    r["sent"] = [start, now(), ttl]
            target = close_time(policy)
            if target and not r["close"] and r["sent"] and now() >= target:
                start = now()
                s.close(ids[lane])
                r["close"] = [start, now()]
            j = len(r["queue"])
            if j < len(QUEUE_AT) and now() >= QUEUE_AT[j]:
                r["queue"].append([now(), *get_queue(s)])
        time.sleep(0.008)
    # Never include cleanup in the measurement.
    for lane, (s, r) in enumerate(zip(screens, rows, strict=True)):
        r["final"] = get_queue(s)
        if lane in ids and (r["final"] != [0, 0, 0] or s.state() != "blank"):
            s.close(ids[lane])
            blank = next(k for k, v in s.templates.items() if v == "blank")
            require(s.stable() == blank)
    return {"scene": scene, "rotation": index, "rows": rows}


def record():
    require(ROOT == Path("/lab") and os.getcwd() == "/lab")
    require(os.environ.get("CLEAR_PRIVATE") == "yes" and not Path("/run/user").exists())
    require(
        not any(
            k in os.environ
            for k in ("DBUS_SESSION_BUS_ADDRESS", "DISPLAY", "WAYLAND_DISPLAY")
        )
    )
    require(
        Path("/proc/net/dev").read_text().splitlines()[2:][0].split(":")[0].strip()
        == "lo"
    )
    require(len(Path("/proc/net/dev").read_text().splitlines()) == 3)
    require(os.getpid() == 1 or os.getppid() == 1)
    with ExitStack() as stack:
        screens = [stack.enter_context(nd.desktop()) for _ in POLICIES]
        for s in screens:
            s.calibrate(prefix="woo_")
        name, _, version, _ = screens[0].notify.GetServerInformation(timeout=2)
        report = {
            "renderer": str(name),
            "version": str(version),
            "templates": [s.templates for s in screens],
            "blocks": [],
        }
        for rotation in range(len(POLICIES)):
            for scene in SCENES:
                block = trial(screens, scene, rotation)
                report["blocks"].append(block)
                print(rotation, scene, flush=True, file=sys.stderr)
        return report


def capture():
    require(not OUT.exists())
    names = ["optional/catch_renew_clear_live.py", "optional/native_display.py"]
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
            "CLEAR_PRIVATE",
            "yes",
            "--chdir",
            "/lab",
            "/usr/bin/python3",
            "-B",
            "-m",
            "optional.catch_renew_clear_live",
            "--inside",
        ]
    )
    raw = subprocess.run(cmd, check=True, stdout=subprocess.PIPE, timeout=220).stdout
    report = json.loads(raw)
    paths.append("research/catch-renew-clear-plan.ko.md")
    report["pins"] = {
        name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in paths
    }
    blob = (json.dumps(report, sort_keys=True, separators=(",", ":")) + "\n").encode()
    with OUT.open("xb") as f:
        f.write(blob)
    print(hashlib.sha256(blob).hexdigest(), len(blob))


if __name__ == "__main__":
    if sys.argv[1:] == ["--inside"]:
        print(json.dumps(record(), separators=(",", ":")))
    elif sys.argv[1:] == ["--capture"]:
        capture()
    else:
        raise SystemExit("Use --capture for an isolated private display")
