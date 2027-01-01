"""Local socket handoffs on six private X servers. All identities are synthetic."""

import hashlib
import json
import os
import signal
import socket
import sqlite3
import subprocess
import sys
import time
from contextlib import ExitStack
from pathlib import Path

from optional import native_display as nd
from optional.catch_renew_overlap_live import (
    BODIES,
    ROOT,
    get_queue,
    log,
    notify,
    private,
    require,
)
from optional.catch_renew_overlap_live import CONFIG as STACK
from optional.catch_renew_takeover_live import calibrate, sample

OUT = ROOT / "results/measured/catch-renew-acknowledge.json"
CONFIG = STACK.replace("history_length = 0", "history_length = 8")
POLICIES = ("hold", "retry", "counts", "history", "receipt", "safe")
SCENES = (
    "drop",
    "busy",
    "active",
    "expired",
    "purge",
    "brief",
    "before",
    "after",
    "paused",
    "tight",
    "past",
)
DROP = {"drop", "busy", "tight", "past"}
WHEN = {"active": 450, "tight": 1510, "past": 2040}
QUEUE = (55, 300, 640, 950, 1260, 1690, 1880, 2110)
APP = "OfferWatch-A-1"
REQUEST = b"private-1/offer-A/episode-1/90000/1920"
STOP = 1800


def call(client, ttl):
    import dbus

    return int(
        client.Notify(
            APP,
            dbus.UInt32(0),
            "",
            "OfferWatch    /    할인 소식",
            BODIES["A"],
            dbus.Array([], signature="s"),
            dbus.Dictionary(
                {"x-dunst-stack-tag": dbus.String("event-A-1")}, signature="sv"
            ),
            dbus.Int32(ttl),
            timeout=2,
        )
    )


def history(cmd):
    rows = []
    for item in cmd.NotificationListHistory(timeout=2):
        require({"id", "appname", "body"}.issubset(set(item)))
        rows.append(
            [
                int(item["id"]),
                str(item["appname"]) == APP,
                str(item["body"]) == BODIES["A"],
            ]
        )
    return rows


def worker(role):
    private()
    import dbus

    address, pid, path, fd, policy, start, drop, kill, brief = json.loads(
        sys.stdin.readline()
    )
    require(
        address.startswith("unix:path=/tmp/offer-screen-") and address.endswith("/bus")
    )
    require(path.startswith("/tmp/offer-screen-") and path.endswith(".sqlite"))
    require(policy in POLICIES)
    sock = socket.socket(fileno=fd)
    sock.settimeout(4)
    incoming = role % 2
    second = role >= 2
    ledger = policy in ("receipt", "safe")
    if incoming:
        bus = dbus.bus.BusConnection(address)
        owner = bus.get_name_owner(nd.SERVICE)
        daemon = dbus.Interface(
            bus.get_object("org.freedesktop.DBus", "/org/freedesktop/DBus"),
            "org.freedesktop.DBus",
        )
        require(int(daemon.GetConnectionUnixProcessID(owner)) == pid)
        obj = bus.get_object(owner, "/org/freedesktop/Notifications")
        client = dbus.Interface(obj, nd.SERVICE)
        cmd = dbus.Interface(obj, nd.COMMANDS)
        props = dbus.Interface(obj, "org.freedesktop.DBus.Properties")
        if ledger:
            db = sqlite3.connect(path, isolation_level=None)
    print("ready", flush=True)
    zero = int(sys.stdin.readline())

    def now():
        return nd.ms() - zero

    def wait(t):
        while (left := t - now()) > 0:
            time.sleep(left / 1000)

    def fail(where):
        if kill == where:
            log("kill", now(), where)
            os.kill(os.getpid(), signal.SIGKILL)

    if not incoming:
        wait(start)
        if not second:
            sock.shutdown(socket.SHUT_RD)
        if not drop:
            sock.sendall(REQUEST)
        log("drop" if drop else "send", now())
        if second:
            result = json.loads(sock.recv(512))
            log("reply", now(), *result)
        sock.close()
        return

    payload = sock.recv(512)
    log("receive", now(), int(bool(payload)))
    if not payload:
        sock.close()
        return
    require(payload == REQUEST)
    ref = 0
    decision = "notify"
    if ledger:
        db.execute("BEGIN IMMEDIATE")
        entry = db.execute("SELECT id FROM inbox WHERE event=?", (payload,)).fetchone()
        log("lookup", now(), entry[0] if entry else None)
        if entry and entry[0]:
            decision = "receipt"
            ref = entry[0]
        elif entry and policy == "safe":
            decision = "unknown"
    if second and policy == "hold":
        decision = "hold"
    if second and policy in ("counts", "history"):
        state = props.GetAll(nd.COMMANDS, timeout=2)
        counts = [int(state[k]) for k in ("paused", "displayedLength", "waitingLength")]
        archive = history(cmd) if policy == "history" else []
        log("check", now(), counts, archive)
        if counts[1] or counts[2]:
            decision = "busy"
        if any(app and body for _, app, body in archive):
            decision = "archived"
    if decision == "notify" and now() >= STOP - (500 if policy == "safe" else 0):
        decision = "late"
    if ledger:
        if decision == "notify":
            db.execute("INSERT OR IGNORE INTO inbox VALUES(?,0)", (payload,))
        db.commit()
    if decision == "notify":
        log("permit", now())
        fail("before")
        begin = now()
        remaining = STOP - begin
        if remaining <= 0 or (policy == "safe" and remaining <= 500):
            decision = "late"
        else:
            duration = min(180 if brief else 730, remaining)
            ref = call(client, duration)
            log("notify", begin, now(), duration, ref)
            fail("after")
            if ledger:
                result = db.execute(
                    "UPDATE inbox SET id=? WHERE event=? AND id=0", (ref, payload)
                )
                require(result.rowcount == 1)
                log("saved", now(), ref)
    if ledger:
        db.close()
    response = [decision, ref]
    try:
        sock.sendall(json.dumps(response).encode())
        log("return", now(), *response)
    except (BrokenPipeError, ConnectionResetError):
        log("lost", now(), *response)
    sock.close()
    if second and ref:
        wait(STOP)
        t = now()
        client.CloseNotification(ref, timeout=2)
        log("close", t, now(), ref)
    bus.close()


def launch(stack, s, scene, policy, rotation):
    path = str(Path(s.env["HOME"]) / f"{scene}-{rotation}.sqlite")
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE inbox(event BLOB PRIMARY KEY,id INTEGER NOT NULL)")
    db.close()
    procs = []
    for second in (False, True):
        pair = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        for inbound, sock in enumerate(pair):
            role = int(second) * 2 + inbound
            fd = sock.fileno()
            p = stack.enter_context(
                subprocess.Popen(
                    [
                        "/usr/bin/python3",
                        "-B",
                        "-m",
                        "optional.catch_renew_acknowledge_live",
                        "--worker",
                        str(role),
                    ],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    text=True,
                    pass_fds=(fd,),
                )
            )
            procs.append(p)
            start = WHEN.get(scene, 1010) if second else 100
            drop = not second and not inbound and scene in DROP
            kill = scene if role == 1 and scene in ("before", "after") else None
            brief = role == 1 and scene == "brief"
            print(
                json.dumps(
                    [
                        s.env["DBUS_SESSION_BUS_ADDRESS"],
                        s.processes[-1].pid,
                        path,
                        fd,
                        policy,
                        start,
                        drop,
                        kill,
                        brief,
                    ]
                ),
                file=p.stdin,
                flush=True,
            )
            sock.close()
    for p in procs:
        require(p.stdout.readline().strip() == "ready")
    return path, procs


def commands(s):
    import dbus

    return dbus.Interface(s.notify, nd.COMMANDS)


def trial(stack, screens, scene, rotation):
    groups = []
    rows = []
    for i, s in enumerate(screens):
        policy = POLICIES[(rotation + i) % 6]
        cmd = commands(s)
        cmd.NotificationClearHistory(timeout=2)
        require(not history(cmd) and get_queue(s) == [0, 0, 0] and s.state() == "blank")
        if scene == "paused":
            s.pause(True)
        groups.append(launch(stack, s, scene, policy, rotation))
        rows.append(
            {
                "policy": policy,
                "actors": [],
                "queue": [],
                "frames": [],
                "unstable": [],
                "extra": None,
            }
        )
    zero = nd.ms() + 100

    def now():
        return nd.ms() - zero

    for _, procs in groups:
        for p in procs:
            print(zero, file=p.stdin, flush=True)
    end = 3020 if scene == "paused" else 2180
    while True:
        for s, r in zip(screens, rows, strict=True):
            sample(s, r, zero)
        if min(r["frames"][-1][1][-1] for r in rows) >= end:
            break
        for s, r in zip(screens, rows, strict=True):
            if r["extra"] is None:
                if scene == "busy" and now() >= 500:
                    t = now()
                    ref = notify(s.notify, "Other", "B", "event-B", 650)
                    r["extra"] = [t, now(), ref]
                if scene == "purge" and now() >= 925:
                    cmd = commands(s)
                    t = now()
                    old = history(cmd)
                    cmd.NotificationClearHistory(timeout=2)
                    r["extra"] = [t, now(), old]
                if scene == "paused" and now() >= 2060:
                    t = now()
                    s.pause(False)
                    r["extra"] = [t, now()]
            j = len(r["queue"])
            if j < len(QUEUE) and now() >= QUEUE[j]:
                t = now()
                r["queue"].append([t, *get_queue(s), now()])
        time.sleep(0.008)
    for s, r, (path, procs) in zip(screens, rows, groups, strict=True):
        for i, p in enumerate(procs):
            code = p.wait(timeout=2)
            require(code in (0, -9))
            r["actors"].append(
                [i, p.pid, code, [json.loads(line) for line in p.stdout]]
            )
        db = sqlite3.connect(path)
        r["stored"] = [
            x[0] for x in db.execute("SELECT id FROM inbox WHERE event=?", (REQUEST,))
        ]
        db.close()
        r["ending"] = get_queue(s)
        r["history"] = history(commands(s))
        require(s.state() == "blank" and r["ending"] == [0, 0, 0])
    return {"scene": scene, "rotation": rotation, "rows": rows}


def record():
    private()
    require(os.getpid() == 1 or os.getppid() == 1)
    nd.CONFIG = CONFIG
    with ExitStack() as stack:
        screens = [stack.enter_context(nd.desktop()) for _ in POLICIES]
        depths = [calibrate(s, i % 2) for i, s in enumerate(screens)]
        name, _, version, _ = screens[0].notify.GetServerInformation(timeout=2)
        doc = {
            "renderer": str(name),
            "version": str(version),
            "templates": [s.templates for s in screens],
            "depths": depths,
            "blocks": [],
            "config": hashlib.sha256(CONFIG.encode()).hexdigest(),
        }
        for rotation in range(6):
            for scene in SCENES:
                with ExitStack() as children:
                    block = trial(children, screens, scene, rotation)
                doc["blocks"].append(block)
                print(rotation, scene, flush=True, file=sys.stderr)
        return doc


def capture():
    require(not OUT.exists())
    names = [
        "optional/catch_renew_overlap_live.py",
        "optional/catch_renew_takeover_live.py",
        "optional/catch_renew_acknowledge_live.py",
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
            "optional.catch_renew_acknowledge_live",
            "--inside",
        ]
    )
    raw = subprocess.run(cmd, check=True, stdout=subprocess.PIPE, timeout=500).stdout
    report = json.loads(raw)
    paths.append("research/catch-renew-acknowledge-plan.ko.md")
    report["pins"] = {
        name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in paths
    }
    blob = (json.dumps(report, sort_keys=True, separators=(",", ":")) + "\n").encode()
    with OUT.open("xb") as f:
        f.write(blob)
    print(hashlib.sha256(blob).hexdigest(), len(blob))


if __name__ == "__main__":
    if (
        len(sys.argv) == 3
        and sys.argv[1] == "--worker"
        and sys.argv[2] in ("0", "1", "2", "3")
    ):
        worker(int(sys.argv[2]))
    elif sys.argv[1:] == ["--inside"]:
        print(json.dumps(record(), separators=(",", ":")))
    elif sys.argv[1:] == ["--capture"]:
        capture()
    else:
        raise SystemExit("Use --capture only for isolated display measurements")
