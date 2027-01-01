"""Offline, fixed-input experiment. Send only to a checked private Dunst owner."""

import hashlib
import json
import os
import select
import sqlite3
import subprocess
import sys
import time
from contextlib import ExitStack
from pathlib import Path

from optional import native_display as nd
from optional.catch_renew_clear_live import ROOT, get_queue, require, sample

OUT = ROOT / "results/measured/catch-renew-overlap.json"
POLICIES = ("auto", "tag", "relay", "fixed", "claim", "sku", "episode")
BROKERS = ("relay", "sku", "episode")
SCENES = ("same", "apps", "styles", "paused", "late", "renew", "abandon", "outage")
QUEUE_TIMES = (55, 275, 425, 670, 1090, 1480, 1760, 1930, 2150, 2490, 2890)
STOP = 3020
LEASE = 730
CONFIG = nd.CONFIG.replace(
    "stack_duplicates = false",
    "stack_duplicates = true\n    hide_duplicate_count = true",
)
BODIES = {
    "A": "A-101   ·   90,000원",
    "A1": "A-101  /  90,000원",
    "A2": "A-101   |   90,000원",
    "B": "B-202   ·   85,000원",
    "wrongA": "A-101   ·   90,001원",
    "wrongB": "B-202   ·   85,001원",
}


def private():
    require(ROOT == Path("/lab") and os.getcwd() == "/lab")
    require(
        os.environ.get("OVERLAP_PRIVATE") == "yes" and not Path("/run/user").exists()
    )
    require(
        not any(
            k in os.environ
            for k in ("DISPLAY", "DBUS_SESSION_BUS_ADDRESS", "WAYLAND_DISPLAY")
        )
    )
    lines = Path("/proc/net/dev").read_text().splitlines()
    require(len(lines) == 3 and lines[2].split(":")[0].strip() == "lo")


def candidate(scene, agent):
    sku = "B" if agent == 3 else "A"
    wave = 2 if scene == "renew" and agent == 2 else 1
    start = (
        350
        if agent == 3
        else 1850
        if agent == 2 and scene in ("late", "renew")
        else 190
        if scene == "abandon" and agent in (1, 2)
        else 100
    )
    deadline = 2080 if sku == "B" else 1760 if scene == "renew" and wave == 1 else 2800
    text = "A" + str(agent) if scene == "styles" and agent in (1, 2) else sku
    app = "Observer" + str(0 if scene in ("same", "styles") else agent)
    return sku, wave, start, deadline, text, app


def notify(client, app, text, tag, ttl=LEASE):
    import dbus

    hints = {"transient": dbus.Boolean(True)}
    if tag:
        hints["x-dunst-stack-tag"] = dbus.String(tag)
    return int(
        client.Notify(
            app,
            dbus.UInt32(0),
            "",
            "OfferWatch    /    할인 소식",
            BODIES[text],
            dbus.Array([], signature="s"),
            dbus.Dictionary(hints, signature="sv"),
            dbus.Int32(ttl),
            timeout=2,
        )
    )


def calibrate(screen):
    blank = screen.stable()
    screen.templates = {blank: "blank"}
    for name in (*BODIES, "A", "B"):
        ref = notify(screen.notify, "OfferWatch", name, None, 10000)
        try:
            key = screen.stable(blank)
        except RuntimeError:
            print("unstable", name, ref, get_queue(screen), file=sys.stderr)
            raise
        if name in screen.templates.values():
            require(screen.templates[key] == name)
        else:
            require(key not in screen.templates)
            screen.templates[key] = name
        screen.close(ref)
        require(screen.stable(key) == blank)


def log(*event):
    print(json.dumps(event), flush=True)


def worker(idx, fd):
    private()
    import dbus

    address, pid, scene, policy, path = json.loads(sys.stdin.readline())
    require(
        address.startswith("unix:path=/tmp/offer-screen-") and address.endswith("/bus")
    )
    require(scene in SCENES and policy in POLICIES)
    require(path.startswith("/tmp/offer-screen-") and path.endswith(".sqlite"))
    delegate = policy in BROKERS
    require((delegate and fd >= 0) or (not delegate and fd == -1 and idx < 4))
    direct = not delegate or idx == 4
    if direct:
        bus = dbus.bus.BusConnection(address)
        server = bus.get_name_owner(nd.SERVICE)
        daemon = dbus.Interface(
            bus.get_object("org.freedesktop.DBus", "/org/freedesktop/DBus"),
            "org.freedesktop.DBus",
        )
        require(int(daemon.GetConnectionUnixProcessID(server)) == pid)
        client = dbus.Interface(
            bus.get_object(server, "/org/freedesktop/Notifications"), nd.SERVICE
        )
    if policy == "claim":
        db = sqlite3.connect(path, isolation_level=None, timeout=1)
    print("ready", flush=True)
    zero = int(sys.stdin.readline())

    def now():
        return nd.ms() - zero

    def wait(goal):
        while (left := goal - now()) > 0:
            time.sleep(left / 1000)

    seen = set()
    timers = []

    def post(agent):
        sku, wave, _, end, text, app = candidate(scene, agent)
        if delegate:
            app = "OfferWatch"
        tag = f"event-{sku}-{wave}" if policy in ("tag", "relay") else None
        start = now()
        if start >= end - 120:
            log("expired", start, agent)
            return
        ref = notify(client, app, text, tag)
        log("notify", start, now(), agent, ref, app, text, tag)
        timers.append((end - 120, ref))

    def drain():
        while timers and min(timers)[0] <= now():
            due, ref = min(timers)
            timers.remove((due, ref))
            start = now()
            client.CloseNotification(ref, timeout=2)
            log("close", start, now(), ref, due)

    if idx == 4:
        while True:
            drain()
            remaining = max(0, min(timers)[0] - now()) / 1000 if timers else None
            if not select.select([fd], [], [], remaining)[0]:
                continue
            item = os.read(fd, 1)
            if not item:
                break
            agent = item[0]
            require(agent < 4)
            log("take", now(), agent)
            if scene == "outage":
                log("halt", now())
                os._exit(42)
            sku, wave, *_ = candidate(scene, agent)
            token = (sku, 0 if policy == "sku" else wave)
            if policy != "relay" and token in seen:
                log("skip", now(), agent)
            else:
                seen.add(token)
                post(agent)
    else:
        sku, wave, start, *_ = candidate(scene, idx)
        wait(start)
        log("awake", now())
        proceed = True
        if policy == "claim":
            at = now()
            c = db.execute("INSERT OR IGNORE INTO won VALUES(?,?,?)", (sku, wave, idx))
            proceed = c.rowcount == 1
            log("claim", at, now(), int(proceed))
            db.close()
        if scene == "abandon" and idx == 0:
            log("halt", now())
            os._exit(42)
        if not proceed or (policy == "fixed" and idx not in (0, 3)):
            log("skip", now(), idx)
        elif delegate:
            at = now()
            try:
                require(os.write(fd, bytes([idx])) == 1)
                log("offer", at, now())
            except BrokenPipeError:
                log("no_reader", at, now())
        else:
            post(idx)
    while timers:
        wait(min(timers)[0])
        drain()
    if direct:
        bus.close()


def launch(stack, screen, scene, policy, rotation):
    address = screen.env["DBUS_SESSION_BUS_ADDRESS"]
    path = str(Path(screen.env["HOME"]) / f"{scene}-{rotation}.sqlite")
    if policy == "claim":
        db = sqlite3.connect(path)
        db.execute(
            "CREATE TABLE won (sku TEXT,wave INTEGER,agent INTEGER,PRIMARY KEY(sku,wave))"
        )
        db.commit()
        db.close()
    rd, wr = os.pipe()
    workers = {}
    try:
        for idx in ([4] if policy in BROKERS else []) + list(range(4)):
            fd = (rd if idx == 4 else wr) if policy in BROKERS else -1
            p = stack.enter_context(
                subprocess.Popen(
                    [
                        "/usr/bin/python3",
                        "-B",
                        "-m",
                        "optional.catch_renew_overlap_live",
                        "--sender",
                        str(idx),
                        str(fd),
                    ],
                    pass_fds=() if fd == -1 else (fd,),
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    text=True,
                )
            )
            workers[idx] = p
            print(
                json.dumps([address, screen.processes[-1].pid, scene, policy, path]),
                file=p.stdin,
                flush=True,
            )
    finally:
        os.close(rd)
        os.close(wr)
    for p in workers.values():
        require(p.stdout.readline().strip() == "ready")
    return workers, path


def trial(stack, screens, scene, rotation):
    groups = []
    rows = []
    for lane, s in enumerate(screens):
        require(s.state() == "blank" and get_queue(s) == [0, 0, 0])
        if scene == "paused":
            s.pause(True)
        policy = POLICIES[(rotation + lane) % len(POLICIES)]
        groups.append(launch(stack, s, scene, policy, rotation))
        rows.append(
            {
                "policy": policy,
                "frames": [],
                "queue": [],
                "resume": None,
                "actors": [],
                "won": [],
            }
        )
    zero = nd.ms() + 100

    def now():
        return nd.ms() - zero

    for workers, _ in groups:
        for p in workers.values():
            print(zero, file=p.stdin, flush=True)
    while True:
        for s, r in zip(screens, rows, strict=True):
            sample(s, r, zero)
        if min(r["frames"][-1][1][-1] for r in rows) >= STOP:
            break
        for s, r in zip(screens, rows, strict=True):
            if scene == "paused" and r["resume"] is None and now() >= 470:
                start = now()
                s.pause(False)
                r["resume"] = [start, now()]
            j = len(r["queue"])
            if j < len(QUEUE_TIMES) and now() >= QUEUE_TIMES[j]:
                start = now()
                r["queue"].append([start, *get_queue(s), now()])
        time.sleep(0.008)
    for s, r, (workers, path) in zip(screens, rows, groups, strict=True):
        for idx, p in sorted(workers.items()):
            status = p.wait(timeout=2)
            require(status in (0, 42))
            r["actors"].append(
                [idx, p.pid, status, [json.loads(line) for line in p.stdout]]
            )
        if r["policy"] == "claim":
            db = sqlite3.connect(path)
            r["won"] = [
                list(x) for x in db.execute("SELECT * FROM won ORDER BY sku,wave")
            ]
            db.close()
        r["final"] = get_queue(s)
        if r["final"] != [0, 0, 0] or s.state() != "blank":
            for _, _, _, rows_seen in r["actors"]:
                for line in rows_seen:
                    if line[0] == "notify":
                        s.close(line[4])
            require(
                s.stable() == next(h for h, v in s.templates.items() if v == "blank")
            )
    return {"rotation": rotation, "scene": scene, "rows": rows}


def record():
    private()
    require(os.getpid() == 1 or os.getppid() == 1)
    nd.CONFIG = CONFIG
    with ExitStack() as stack:
        screens = [stack.enter_context(nd.desktop()) for _ in POLICIES]
        for s in screens:
            calibrate(s)
        name, _, version, _ = screens[0].notify.GetServerInformation(timeout=2)
        doc = {
            "renderer": str(name),
            "version": str(version),
            "templates": [s.templates for s in screens],
            "blocks": [],
            "config": hashlib.sha256(CONFIG.encode()).hexdigest(),
        }
        for rotation in range(len(POLICIES)):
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
            "optional.catch_renew_overlap_live",
            "--inside",
        ]
    )
    raw = subprocess.run(cmd, check=True, stdout=subprocess.PIPE, timeout=430).stdout
    report = json.loads(raw)
    paths.append("research/catch-renew-overlap-plan.ko.md")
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
        and sys.argv[1] == "--sender"
        and sys.argv[2] in ("0", "1", "2", "3", "4")
    ):
        worker(int(sys.argv[2]), int(sys.argv[3]))
    elif sys.argv[1:] == ["--inside"]:
        print(json.dumps(record(), separators=(",", ":")))
    elif sys.argv[1:] == ["--capture"]:
        capture()
    else:
        raise SystemExit("Use --capture for an isolated private display")
