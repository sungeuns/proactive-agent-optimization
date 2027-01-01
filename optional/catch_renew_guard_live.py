"""Fixed synthetic reminder workers inside an isolated, disposable X11 lab."""

import hashlib
import json
import os
import signal
import subprocess
import sys
import time
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace

from optional import native_display as nd
from optional.catch_renew_clear_live import (
    ASK,
    END,
    GUARD,
    ROOT,
    STOP,
    get_queue,
    require,
    sample,
)

OUT = ROOT / "results/measured/catch-renew-guard-live.json"
POLICIES = ("alive", "alone", "pass", "gap", "owner", "freeze", "lost")
OWNER = ("owner", "freeze", "lost")
SCENES = ("free", "late", "return")
QUEUE_AT = (60, 280, 620, 1320, 1520, 1710, 1910, 2230, 4050)


def private():
    require(ROOT == Path("/lab") and os.getcwd() == "/lab")
    require(os.environ.get("GUARD_PRIVATE") == "yes" and not Path("/run/user").exists())
    require(
        not any(
            k in os.environ
            for k in ("DBUS_SESSION_BUS_ADDRESS", "DISPLAY", "WAYLAND_DISPLAY")
        )
    )
    lines = Path("/proc/net/dev").read_text().splitlines()
    require(len(lines) == 3 and lines[2].split(":")[0].strip() == "lo")


def worker(role, policy, channel):
    private()
    import dbus

    def log(*values):
        print(json.dumps(values), flush=True)

    address, pid = json.loads(sys.stdin.readline())
    require(
        address.startswith("unix:path=/tmp/offer-screen-") and address.endswith("/bus")
    )
    bus = dbus.bus.BusConnection(address)
    owner = bus.get_name_owner(nd.SERVICE)
    db = dbus.Interface(
        bus.get_object("org.freedesktop.DBus", "/org/freedesktop/DBus"),
        "org.freedesktop.DBus",
    )
    require(int(db.GetConnectionUnixProcessID(owner)) == pid)
    client = SimpleNamespace(
        notify=dbus.Interface(
            bus.get_object(owner, "/org/freedesktop/Notifications"), nd.SERVICE
        ),
        check=lambda: None,
    )
    print("ready", flush=True)
    zero = int(sys.stdin.readline())

    def now():
        return nd.ms() - zero

    def wait(target):
        while (left := target - now()) > 0:
            time.sleep(left / 1000)

    def send():
        at = now()
        require(ASK <= at < END)
        ref = nd.Screen.send(client, "woo_exact", timeout=END - at)
        log("sent", at, now(), ref, END - at)
        return ref

    def close(ref):
        wait(END - GUARD)
        start = now()
        nd.Screen.close(client, ref)
        log("close", start, now(), ref)

    if role == "agent":
        wait(ASK)
        if policy in OWNER:
            at = now()
            os.write(channel, b"show")
            log("order", at, now())
        else:
            ref = send()
            if policy == "pass":
                at = now()
                os.write(channel, str(ref).encode("ascii"))
                log("pass", at, now(), ref)
            elif policy == "gap":
                # The notification ID is available but its transfer is blocked.
                log("blocked", now(), ref)
                wait(900)
                os.write(channel, str(ref).encode("ascii"))
                log("pass", now(), now(), ref)
            else:
                close(ref)
    else:
        item = os.read(channel, 64)
        if not item:
            log("eof", now())
        elif policy in OWNER:
            require(item == b"show")
            log("received", now())
            close(send())
        else:
            log("armed", now(), int(item))
            close(int(item))
    wait(2450)
    bus.close()


def launch(stack, s, policy):
    actors = {}
    rd, wr = os.pipe()
    try:
        for role in ["agent"] if policy in ("alive", "alone") else ["guard", "agent"]:
            fd = wr if role == "agent" else rd
            proc = stack.enter_context(
                subprocess.Popen(
                    [
                        "/usr/bin/python3",
                        "-B",
                        "-m",
                        "optional.catch_renew_guard_live",
                        role,
                        policy,
                        str(fd),
                    ],
                    pass_fds=(fd,),
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    text=True,
                )
            )
            actors[role] = proc
            print(
                json.dumps([s.env["DBUS_SESSION_BUS_ADDRESS"], s.processes[-1].pid]),
                file=proc.stdin,
                flush=True,
            )
    finally:
        os.close(rd)
        os.close(wr)
    return actors


def trial(stack, screens, scene, index):
    rows, workers = [], []
    for lane, s in enumerate(screens):
        require(get_queue(s) == [0, 0, 0] and s.state() == "blank")
        if scene == "late":
            s.pause(True)
        policy = POLICIES[(lane + index) % len(POLICIES)]
        workers.append(launch(stack, s, policy))
        rows.append(
            {
                "policy": policy,
                "pause": None,
                "resume": None,
                "queue": [],
                "frames": [],
                "fault": [],
                "recover": [],
                "logs": {},
                "exit": {},
            }
        )
    for actors in workers:
        for p in actors.values():
            require(p.stdout.readline().strip() == "ready")
    zero = nd.ms() + 100
    for actors in workers:
        for p in actors.values():
            print(zero, file=p.stdin, flush=True)

    def now():
        return nd.ms() - zero

    while True:
        for s, r in zip(screens, rows, strict=True):
            sample(s, r, zero)
        if min(r["frames"][-1][1][-1] for r in rows) >= STOP:
            break
        for s, r, actors in zip(screens, rows, workers, strict=True):
            policy = r["policy"]
            if now() >= 400 and not r["fault"] and policy != "alive":
                for who in (
                    ("agent", "guard") if policy in ("freeze", "lost") else ("agent",)
                ):
                    p = actors[who]
                    start = now()
                    if policy == "freeze":
                        p.send_signal(signal.SIGSTOP)
                        pid, state = os.waitpid(p.pid, os.WUNTRACED)
                        require(pid == p.pid and os.WIFSTOPPED(state))
                        result = os.WSTOPSIG(state)
                    else:
                        p.kill()
                        result = p.wait(timeout=1)
                    r["fault"].append([who, start, now(), result])
            if now() >= 2100 and not r["recover"] and policy == "freeze":
                for who, p in actors.items():
                    start = now()
                    p.send_signal(signal.SIGCONT)
                    pid, state = os.waitpid(p.pid, os.WCONTINUED)
                    require(pid == p.pid and os.WIFCONTINUED(state))
                    r["recover"].append([who, start, now()])
            if scene == "return" and not r["pause"] and now() >= 1250:
                start = now()
                s.pause(True)
                r["pause"] = [start, now()]
            if scene != "free" and not r["resume"] and now() >= 1800:
                start = now()
                s.pause(False)
                r["resume"] = [start, now()]
            j = len(r["queue"])
            if j < len(QUEUE_AT) and now() >= QUEUE_AT[j]:
                start = now()
                r["queue"].append([start, *get_queue(s), now()])
        time.sleep(0.008)
    for s, r, actors in zip(screens, rows, workers, strict=True):
        for role, p in actors.items():
            r["exit"][role] = p.wait(timeout=1)
            r["logs"][role] = [json.loads(line) for line in p.stdout]
        r["final"] = get_queue(s)
        if r["final"] != [0, 0, 0] or s.state() != "blank":
            for records in r["logs"].values():
                for line in records:
                    if line[0] == "sent":
                        s.close(line[3])
            require(
                s.stable() == next(k for k, v in s.templates.items() if v == "blank")
            )
    return {"scene": scene, "rotation": index, "rows": rows}


def record():
    private()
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
                with ExitStack() as children:
                    block = trial(children, screens, scene, rotation)
                report["blocks"].append(block)
                print(rotation, scene, flush=True, file=sys.stderr)
        return report


def capture():
    require(not OUT.exists())
    names = [
        "optional/catch_renew_guard_live.py",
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
            "GUARD_PRIVATE",
            "yes",
            "--chdir",
            "/lab",
            "/usr/bin/python3",
            "-B",
            "-m",
            "optional.catch_renew_guard_live",
            "--inside",
        ]
    )
    raw = subprocess.run(cmd, check=True, stdout=subprocess.PIPE, timeout=220).stdout
    report = json.loads(raw)
    paths.append("research/catch-renew-guard-live-plan.ko.md")
    report["pins"] = {
        name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in paths
    }
    blob = (json.dumps(report, sort_keys=True, separators=(",", ":")) + "\n").encode()
    with OUT.open("xb") as f:
        f.write(blob)
    print(hashlib.sha256(blob).hexdigest(), len(blob))


if __name__ == "__main__":
    if (
        len(sys.argv) == 4
        and sys.argv[1] in ("agent", "guard")
        and sys.argv[2] in POLICIES
    ):
        worker(sys.argv[1], sys.argv[2], int(sys.argv[3]))
    elif sys.argv[1:] == ["--inside"]:
        print(json.dumps(record(), separators=(",", ":")))
    elif sys.argv[1:] == ["--capture"]:
        capture()
    else:
        raise SystemExit("Use --capture for an isolated private display")
