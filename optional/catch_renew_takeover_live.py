"""Offline two-item laboratory. Fixed synthetic terms and isolated displays only."""

import hashlib
import json
import os
import signal
import sqlite3
import subprocess
import sys
import time
from contextlib import ExitStack
from pathlib import Path

from optional import native_display as nd
from optional.catch_renew_overlap_live import (
    CONFIG,
    ROOT,
    get_queue,
    log,
    notify,
    private,
    require,
)

OUT = ROOT / "results/measured/catch-renew-takeover.json"
POLICIES = ("single", "ready", "blind", "retry", "hold", "first")
SCENES = (
    "normal",
    "claim",
    "owner",
    "delayed",
    "before",
    "after",
    "before_late",
    "after_late",
    "stopped",
    "armed_stop",
    "queue_lost",
    "queue_saved",
)
DELAYED = {"delayed", "before_late", "after_late"}
PAUSED = {"queue_lost", "queue_saved"}
RESUME = {"stopped", "armed_stop"}
DUE = {"A": 2800, "B": 2080}
QUEUE_TIMES = (55, 225, 320, 570, 980, 1260, 1700, 1910, 2200, 2590, 2750, 2970)
DEFS = """
CREATE TABLE work(
    sku TEXT PRIMARY KEY, stage TEXT, owner INTEGER, epoch INTEGER,
    changed INTEGER, ref INTEGER, closed INTEGER
);
CREATE TABLE history(
    seq INTEGER PRIMARY KEY, sku TEXT, stage TEXT, owner INTEGER,
    epoch INTEGER, changed INTEGER, ref INTEGER, closed INTEGER
);
CREATE TRIGGER posted AFTER INSERT ON work BEGIN
    INSERT INTO history VALUES(NULL,new.sku,new.stage,new.owner,new.epoch,new.changed,new.ref,new.closed);
END;
CREATE TRIGGER revised AFTER UPDATE ON work BEGIN
    INSERT INTO history VALUES(NULL,new.sku,new.stage,new.owner,new.epoch,new.changed,new.ref,new.closed);
END;
"""


def calibrate(screen, reverse):
    blank = screen.stable()
    screen.templates = {blank: "blank"}
    depths = {}
    for name in ("A", "B", "wrongA", "wrongB")[:: (-1 if reverse else 1)]:
        ref = notify(screen.notify, "Control", name, None, 10000)
        waiting = []
        for depth in range(4):
            if depth:
                waiting.append(
                    notify(
                        screen.notify,
                        "Wait" + str(depth),
                        "wrongA" if reverse else "wrongB",
                        None,
                        10000,
                    )
                )
            image = screen.stable(blank)
            require(
                get_queue(screen) == [0, 1, depth] and image not in screen.templates
            )
            screen.templates[image] = name
            depths[image] = depth
        for item in reversed(waiting):
            screen.close(item)
        screen.close(ref)
        require(screen.stable() == blank)
    return depths


def sample(screen, row, zero):
    def frame():
        a = nd.ms()
        image = screen.pixels()
        b = nd.ms()
        return [
            a - zero,
            b - zero,
            hashlib.sha256(image).hexdigest() if b - a <= 4 else "read-gap",
        ]

    at, end, h = frame()
    if h not in screen.templates:
        reads = [[at, end, h], frame(), frame()]
        fixed = (
            reads[1][2] == reads[2][2]
            and reads[2][2] in screen.templates
            and reads[2][1] - at <= 8
        )
        row["unstable"].append([reads, fixed])
        if fixed:
            _, end, h = reads[2]
    frames = row["frames"]
    if not frames or frames[-1][0] != h:
        frames.append([h, []])
    frames[-1][1].append(end)


def fail():
    os.kill(os.getpid(), signal.SIGKILL)


def worker(role):
    private()
    import dbus

    address, pid, path, scene, policy = json.loads(sys.stdin.readline())
    require(
        address.startswith("unix:path=/tmp/offer-screen-") and address.endswith("/bus")
    )
    require(path.startswith("/tmp/offer-screen-") and path.endswith(".sqlite"))
    require(policy in POLICIES and scene in SCENES)
    db = sqlite3.connect(path, timeout=1, isolation_level=None)
    if role >= 2:
        bus = dbus.bus.BusConnection(address)
        owner = bus.get_name_owner(nd.SERVICE)
        daemon = dbus.Interface(
            bus.get_object("org.freedesktop.DBus", "/org/freedesktop/DBus"),
            "org.freedesktop.DBus",
        )
        require(int(daemon.GetConnectionUnixProcessID(owner)) == pid)
        client = dbus.Interface(
            bus.get_object(owner, "/org/freedesktop/Notifications"), nd.SERVICE
        )
    print("ready", flush=True)
    zero = int(sys.stdin.readline())

    def now():
        return nd.ms() - zero

    def wait(at):
        while (left := at - now()) > 0:
            time.sleep(left / 1000)

    def fault(name):
        log("kill", now(), name)
        fail()

    def pause():
        log("stop", now())
        os.kill(os.getpid(), signal.SIGSTOP)
        log("back", now())

    if role in (0, 1):
        sku = "A" if role == 0 else "B"
        wait(100 if role == 0 else 350)
        db.execute("INSERT INTO work VALUES(?,'claim',?,0,?,0,0)", (sku, role, now()))
        log("claim", now(), sku)
        if role == 0 and scene == "claim":
            fault("claim")
        done = db.execute(
            "UPDATE work SET stage='ready',changed=? WHERE sku=? AND stage='claim' AND owner=?",
            (now(), sku, role),
        )
        log("ready", now(), sku, done.rowcount)
        db.close()
        return

    def dispatch(sku, epoch):
        first = role == 2 and sku == "A"
        if first and scene in ("owner", "delayed"):
            fault("owner")
        if first and scene == "stopped":
            pause()
        if now() >= DUE[sku] - 120:
            log("late", now(), sku)
            return
        before = now()
        intent = db.execute(
            "UPDATE work SET stage='armed',changed=? WHERE sku=? AND stage='owned' AND owner=? AND epoch=?",
            (before, sku, role, epoch),
        )
        log("arm", before, now(), sku, epoch, intent.rowcount)
        if not intent.rowcount and policy != "blind":
            return
        if first and scene in ("before", "before_late"):
            fault("armed")
        if first and scene == "armed_stop":
            pause()
        start = now()
        if start >= DUE[sku] - 120:
            log("late", start, sku)
            return
        ref = notify(client, "OfferWatch", sku, "event-" + sku + "-1")
        log("notify", start, now(), sku, epoch, ref)
        if first and scene in ("after", "after_late", "queue_lost"):
            fault("reply")
        at = now()
        result = db.execute(
            "UPDATE work SET stage='sent',ref=?,changed=? WHERE sku=? AND owner=? AND epoch=? AND stage='armed'",
            (ref, at, sku, role, epoch),
        )
        log("saved", at, now(), sku, epoch, ref, result.rowcount)
        if first and scene == "queue_saved":
            fault("saved")

    def take(target):
        wait(target)
        db.execute("BEGIN IMMEDIATE")
        tick = now()
        snapshot = db.execute("SELECT * FROM work ORDER BY sku").fetchall()
        selected = []
        for sku, stage, _, epoch, updated, _, _ in snapshot:
            if role == 2:
                accept = stage == "ready"
            else:
                phases = {"ready"}
                if policy != "ready":
                    phases.update(("claim", "owned"))
                if policy in ("retry", "blind"):
                    phases.add("armed")
                accept = tick - updated >= 80 and stage in phases
            if accept and tick < DUE[sku] - 120:
                db.execute(
                    "UPDATE work SET stage='owned',owner=?,epoch=?,changed=? WHERE sku=?",
                    (role, epoch + 1, tick, sku),
                )
                selected.append([sku, epoch + 1])
        db.commit()
        if policy == "first":
            selected.sort(key=lambda x: DUE[x[0]])
        log("visit", target, tick, now(), snapshot, selected)
        for sku, epoch in selected:
            dispatch(sku, epoch)

    for target in (
        (160, 420) if role == 2 else (1100,) if scene in DELAYED else (270, 470)
    ):
        take(target)
    for sku in ("B", "A"):
        wait(DUE[sku] - 120)
        db.execute("BEGIN IMMEDIATE")
        receipt = db.execute(
            "SELECT ref FROM work WHERE sku=? AND stage='sent' AND closed=0", (sku,)
        ).fetchone()
        if receipt:
            db.execute("UPDATE work SET closed=1,changed=? WHERE sku=?", (now(), sku))
        db.commit()
        if receipt:
            start = now()
            client.CloseNotification(receipt[0], timeout=2)
            log("close", start, now(), sku, receipt[0])
    db.close()
    bus.close()


def launch(stack, s, scene, policy, index):
    path = str(Path(s.env["HOME"]) / f"{scene}-{index}.sqlite")
    db = sqlite3.connect(path)
    db.executescript(DEFS)
    db.close()
    processes = []
    for role in range(3 if policy == "single" else 5):
        p = stack.enter_context(
            subprocess.Popen(
                [
                    "/usr/bin/python3",
                    "-B",
                    "-m",
                    "optional.catch_renew_takeover_live",
                    "--worker",
                    str(role),
                ],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                text=True,
            )
        )
        processes.append(p)
        print(
            json.dumps(
                [
                    s.env["DBUS_SESSION_BUS_ADDRESS"],
                    s.processes[-1].pid,
                    path,
                    scene,
                    policy,
                ]
            ),
            file=p.stdin,
            flush=True,
        )
    for p in processes:
        require(p.stdout.readline().strip() == "ready")
    return path, processes


def trial(stack, screens, scene, rotation):
    groups = []
    rows = []
    for lane, s in enumerate(screens):
        policy = POLICIES[(lane + rotation) % 6]
        require(get_queue(s) == [0, 0, 0] and s.state() == "blank")
        if scene in PAUSED:
            s.pause(True)
        groups.append(launch(stack, s, scene, policy, rotation))
        rows.append(
            {
                "policy": policy,
                "actors": [],
                "queue": [],
                "frames": [],
                "unstable": [],
                "back": None,
                "resume": None,
            }
        )
    zero = nd.ms() + 100

    def now():
        return nd.ms() - zero

    for _, processes in groups:
        for p in processes:
            print(zero, file=p.stdin, flush=True)
    queue_times = QUEUE_TIMES + ((3340, 3800) if scene in PAUSED else ())
    final = 3900 if scene in PAUSED else 3020
    while True:
        for s, r in zip(screens, rows, strict=True):
            sample(s, r, zero)
        if min(r["frames"][-1][1][-1] for r in rows) >= final:
            break
        for s, r, (_, procs) in zip(screens, rows, groups, strict=True):
            if scene in RESUME and r["back"] is None and now() >= 1820:
                start = now()
                pid, status = os.waitpid(procs[2].pid, os.WUNTRACED | os.WNOHANG)
                require(pid == procs[2].pid and os.WIFSTOPPED(status))
                procs[2].send_signal(signal.SIGCONT)
                r["back"] = [start, now(), os.WSTOPSIG(status)]
            if scene in PAUSED and r["resume"] is None and now() >= 2880:
                start = now()
                s.pause(False)
                r["resume"] = [start, now()]
            i = len(r["queue"])
            if i < len(queue_times) and now() >= queue_times[i]:
                at = now()
                r["queue"].append([at, *get_queue(s), now()])
        time.sleep(0.008)
    for s, r, (path, procs) in zip(screens, rows, groups, strict=True):
        for i, p in enumerate(procs):
            code = p.wait(timeout=2)
            require(code in (0, -9))
            r["actors"].append(
                [i, p.pid, code, [json.loads(line) for line in p.stdout]]
            )
        db = sqlite3.connect(path)
        r["history"] = db.execute("SELECT * FROM history ORDER BY seq").fetchall()
        r["final"] = db.execute("SELECT * FROM work ORDER BY sku").fetchall()
        db.close()
        r["ending"] = get_queue(s)
        if s.state() != "blank" or r["ending"] != [0, 0, 0]:
            for _, _, _, actions in r["actors"]:
                for action in actions:
                    if action[0] == "notify":
                        s.close(action[-1])
            require(
                s.stable() == next(k for k, v in s.templates.items() if v == "blank")
            )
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
            "optional.catch_renew_takeover_live",
            "--inside",
        ]
    )
    raw = subprocess.run(cmd, check=True, stdout=subprocess.PIPE, timeout=500).stdout
    report = json.loads(raw)
    paths.append("research/catch-renew-takeover-plan.ko.md")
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
        and sys.argv[2] in ("0", "1", "2", "3", "4")
    ):
        worker(int(sys.argv[2]))
    elif sys.argv[1:] == ["--inside"]:
        print(json.dumps(record(), separators=(",", ":")))
    elif sys.argv[1:] == ["--capture"]:
        capture()
    else:
        raise SystemExit("Use --capture only for isolated display measurements")
