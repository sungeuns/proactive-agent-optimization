"""Short-lived quotes. Only synthetic terms and private local processes in bwrap."""

import hashlib
import json
import os
import select
import signal
import socket
import sqlite3
import subprocess
import sys
import time
from contextlib import ExitStack
from pathlib import Path

from optional import native_display as nd
from optional.catch_renew_overlap_live import ROOT, get_queue, log, private, require
from optional.catch_renew_takeover_live import sample

OUT = ROOT / "results/measured/catch-renew-lease.json"
POLICIES = ("push", "poll", "withdraw", "long", "brief", "guard")
SCENES = (
    "stable",
    "online",
    "lost",
    "disconnect",
    "silent",
    "sold",
    "dead",
    "parked",
    "same",
    "late",
)
KILLS = {"dead", "parked"}
EOF = {"disconnect", "same", "late"}
STALL = {"silent", "sold"}
CUT = 2780
QUEUE = (330, 755, 1020, 1230, 1390, 1570, 1940, 2620, 2850, 2990)
PRICES = {
    "old": "90,000원",
    "new": "95,000원",
    "wrongOld": "90,001원",
    "wrongNew": "95,001원",
}
STORE = """
CREATE TABLE current(ref INTEGER, rev INTEGER, until INTEGER);
INSERT INTO current VALUES(0,0,0);
CREATE TABLE journal(id INTEGER PRIMARY KEY,ref INTEGER, rev INTEGER, until INTEGER);
CREATE TRIGGER change AFTER UPDATE ON current BEGIN INSERT INTO journal VALUES(NULL,new.ref,new.rev,new.until); END;
"""


def values(scene, t):
    changed = t >= 900 and scene not in ("stable", "same")
    sold = changed and scene == "sold"
    return [
        1 + int(changed),
        100000,
        10000,
        5000 if changed else 0,
        0 if sold else 1,
        None if sold else 95000 if changed else 90000,
    ]


def check_terms(terms):
    rev, regular, coupon, fee, stock, total = terms
    require(
        type(rev) is int and rev in (1, 2) and type(stock) is int and stock in (0, 1)
    )
    require(
        all(type(v) is int for v in (regular, coupon, fee))
        and regular > coupon > 0
        and fee >= 0
    )
    if not stock:
        require(total is None)
        return None
    require(
        type(total) is int
        and regular - coupon + fee == total
        and total in (90000, 95000)
    )
    return "old" if total == 90000 else "new"


def display(client, which, ref, duration):
    import dbus

    require(duration > 0)
    return int(
        client.Notify(
            "OfferWatch",
            dbus.UInt32(ref),
            "",
            "OfferWatch   /   OW-42",
            "행사 상품  ·  쿠폰과 배송비 적용 " + PRICES[which],
            dbus.Array([], signature="s"),
            dbus.Dictionary({"transient": dbus.Boolean(True)}, signature="sv"),
            dbus.Int32(duration),
            timeout=2,
        )
    )


def calibrate(s):
    blank = s.stable()
    s.templates = {blank: "blank"}
    for which in (*PRICES, "old", "new"):
        ref = display(s.notify, which, 0, 5000)
        h = s.stable(blank)
        if which in s.templates.values():
            require(s.templates.get(h) == which)
        else:
            require(h not in s.templates)
            s.templates[h] = which
        s.close(ref)
        require(s.stable() == blank)


def worker(role):
    private()
    import dbus

    address, pid, path, fds, policy = json.loads(sys.stdin.readline())
    require(
        address.startswith("unix:path=/tmp/offer-screen-") and address.endswith("/bus")
    )
    require(
        path.startswith("/tmp/offer-screen-")
        and path.endswith(".sqlite")
        and policy in POLICIES
    )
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
    db = sqlite3.connect(path, isolation_level=None)
    socks = [socket.socket(fileno=f) for f in fds]
    print("ready", flush=True)
    zero = int(sys.stdin.readline())

    def now():
        return nd.ms() - zero

    def snapshot():
        return db.execute("SELECT * FROM current").fetchone()

    def update(trigger, quote=None):
        db.execute("BEGIN IMMEDIATE")
        ref, rev, until = snapshot()
        tick = now()
        if trigger == "timer" and (not ref or tick < until):
            db.commit()
            return
        label = None
        if quote:
            source, terms = quote
            label = check_terms(terms)
            if ref and rev == terms[0] and policy in ("push", "poll", "withdraw"):
                db.commit()
                log("keep", tick, ref, rev)
                return
            rev = terms[0]
        if label:
            until = min(
                CUT, source + {"long": 700, "brief": 400, "guard": 400}.get(policy, CUT)
            )
            tick = now()
            if until > tick:
                new = display(client, label, ref, until - tick)
                done = now()
                log("show", tick, done, label, ref, new, source, until)
                ref = new
            else:
                db.commit()
                log("late", tick, source)
                return
        else:
            if ref:
                client.CloseNotification(ref, timeout=2)
                log("close", tick, now(), ref, trigger)
            elif quote is None:
                db.commit()
                return
            ref = until = 0
        db.execute("UPDATE current SET ref=?,rev=?,until=?", (ref, rev, until))
        db.commit()

    if role == 2:
        while now() < CUT + 85:
            ref, _, deadline = snapshot()
            if ref and now() >= deadline:
                update("timer")
            time.sleep(0.004)
    else:
        active = None
        pending = None
        due = None
        period = {"push": None, "long": 600}.get(policy, 300)

        def query(cause):
            nonlocal due, pending
            t = now()
            active.sendall(json.dumps([t, cause]).encode())
            log("get", t, cause)
            pending = t
            due = t + period if period else None

        while now() < CUT:
            for sock in select.select(socks, [], [], 0.003)[0]:
                msg = sock.recv(2048)
                at = now()
                if not msg:
                    log("eof", at)
                    socks.remove(sock)
                    sock.close()
                    if sock is active:
                        active = due = pending = None
                        if policy == "withdraw":
                            update("disconnect")
                    continue
                kind, *parts = json.loads(msg)
                if kind == "open":
                    log("open", at)
                    active = sock
                    pending = None
                    query("open")
                elif kind == "change":
                    require(active == sock)
                    log("change", at)
                    query("notice")
                else:
                    source, requested, terms = parts
                    require(kind == "quote" and sock is active and requested == pending)
                    log("answer", at, source, requested, terms)
                    pending = None
                    update("sold", (source, terms))
            if pending is not None and now() >= pending + 100:
                log("timeout", now(), pending)
                pending = None
                if policy == "withdraw":
                    update("timeout")
            if due and due <= now() < CUT - 60:
                query("poll")
        update("end")
    db.close()
    for sock in socks:
        sock.close()
    bus.close()


def launch(stack, s, policy, scene, index):
    path = str(Path(s.env["HOME"]) / f"{scene}-{index}.sqlite")
    db = sqlite3.connect(path)
    db.executescript(STORE)
    db.close()
    parents = []
    procs = {}
    roles = [0] + ([1] if scene in KILLS else []) + ([2] if policy == "guard" else [])
    for role in roles:
        children = []
        count = 0 if role == 2 else 2 if scene in EOF else 1
        for _ in range(count):
            a, b = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
            children.append(b)
            parents.append(stack.enter_context(a))
        fds = [sock.fileno() for sock in children]
        p = stack.enter_context(
            subprocess.Popen(
                [
                    "/usr/bin/python3",
                    "-B",
                    "-m",
                    "optional.catch_renew_lease_live",
                    "--worker",
                    str(role),
                ],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                pass_fds=fds,
                text=True,
            )
        )
        procs[role] = p
        print(
            json.dumps(
                [
                    s.env["DBUS_SESSION_BUS_ADDRESS"],
                    s.processes[-1].pid,
                    path,
                    fds,
                    policy,
                ]
            ),
            file=p.stdin,
            flush=True,
        )
        for sock in children:
            sock.close()
    for p in procs.values():
        require(p.stdout.readline().strip() == "ready")
    return path, procs, parents


def schedule(scene):
    events = [(100, "open")]
    if scene == "parked":
        events.append((750, "pause"))
    if scene in EOF | KILLS | STALL:
        events.append(
            (810, "eof" if scene in EOF else "kill" if scene in KILLS else "mute")
        )
    if scene == "online":
        events.append((900, "notice"))
    if scene == "parked":
        events.append((1450, "release"))
    if scene in EOF | KILLS | STALL:
        events.append((2450 if scene == "late" else 1700, "restore"))
    return events


def trial(stack, screens, scene, rotation):
    groups = []
    rows = []
    for lane, s in enumerate(screens):
        policy = POLICIES[(lane + rotation) % 6]
        require(get_queue(s) == [0, 0, 0] and s.state() == "blank")
        groups.append(launch(stack, s, policy, scene, rotation))
        rows.append(
            {
                "policy": policy,
                "actors": [],
                "queue": [],
                "frames": [],
                "unstable": [],
                "events": [],
                "wire": [],
            }
        )
    zero = nd.ms() + 100

    def now():
        return nd.ms() - zero

    for _, procs, _ in groups:
        for p in procs.values():
            print(zero, file=p.stdin, flush=True)
    events = schedule(scene)
    while True:
        for s, r in zip(screens, rows, strict=True):
            sample(s, r, zero)
        if min(r["frames"][-1][1][-1] for r in rows) >= 3080:
            break
        for s, r, (_, ps, parents) in zip(screens, rows, groups, strict=True):
            i = len(r["events"])
            if i < len(events) and now() >= events[i][0]:
                at = now()
                kind = events[i][1]
                if kind == "open":
                    parents[0].sendall(b'["open"]')
                elif kind == "notice":
                    parents[0].sendall(b'["change"]')
                elif kind == "restore":
                    parents[-1].sendall(b'["open"]')
                elif kind == "kill":
                    ps[0].kill()
                    require(ps[0].wait(timeout=1) == -signal.SIGKILL)
                    parents[0].close()
                elif kind == "eof":
                    parents[0].close()
                elif kind in ("pause", "release"):
                    s.pause(kind == "pause")
                r["events"].append([kind, at, now()])
            for sock in parents:
                if sock.fileno() < 0 or not select.select([sock], [], [], 0)[0]:
                    continue
                msg = sock.recv(2048)
                if not msg:
                    sock.close()
                    continue
                requested, cause = json.loads(msg)
                t = now()
                terms = None if r["events"][-1][0] == "mute" else values(scene, t)
                if terms is not None:
                    sock.sendall(json.dumps(["quote", t, requested, terms]).encode())
                r["wire"].append([requested, cause, t, terms])
            j = len(r["queue"])
            if j < len(QUEUE) and now() >= QUEUE[j]:
                at = now()
                r["queue"].append([at, *get_queue(s), now()])
        time.sleep(0.007)
    for s, r, (path, ps, _) in zip(screens, rows, groups, strict=True):
        for role, p in ps.items():
            code = p.wait(timeout=1)
            require(code in (0, -9))
            r["actors"].append(
                [role, p.pid, code, [json.loads(line) for line in p.stdout]]
            )
        db = sqlite3.connect(path)
        r["journal"] = db.execute("SELECT * FROM journal ORDER BY id").fetchall()
        db.close()
        r["ending"] = get_queue(s)
        require(s.state() == "blank" and r["ending"] == [0, 0, 0])
    return {"rotation": rotation, "scene": scene, "rows": rows}


def record():
    private()
    require(os.getpid() == 1 or os.getppid() == 1)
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
            "config": hashlib.sha256(nd.CONFIG.encode()).hexdigest(),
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
        "optional/catch_renew_lease_live.py",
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
            "optional.catch_renew_lease_live",
            "--inside",
        ]
    )
    raw = subprocess.run(cmd, check=True, stdout=subprocess.PIPE, timeout=500).stdout
    report = json.loads(raw)
    paths.append("research/catch-renew-lease-plan.ko.md")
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
        and sys.argv[2] in ("0", "1", "2")
    ):
        worker(int(sys.argv[2]))
    elif sys.argv[1:] == ["--inside"]:
        print(json.dumps(record(), separators=(",", ":")))
    elif sys.argv[1:] == ["--capture"]:
        capture()
    else:
        raise SystemExit("Use --capture only for isolated display measurements")
