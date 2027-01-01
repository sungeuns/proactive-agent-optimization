"""Crash-window trial, exclusively on synthetic Xvfb servers in a private namespace."""

import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path

from tools import offerwatch_renew_pocket_demo as demo
from tools import offerwatch_renew_show as receiver

from . import native_display as nd

watch, need = receiver.watch, receiver.watch.need
OUT = Path("/out")
KEY = ["shop-kr", "WX-101", "63122"]
POLICIES = ("take", "reply", "timer", "seen")
SCENES = (
    "normal",
    "before",
    "after",
    "paused",
    "brief",
    "renew",
    "revoke",
    "blind",
    "late",
)


def private():
    need(Path.cwd() == Path("/lab") and not Path("/run/user").exists())
    need(
        [n for _, n in socket.if_nameindex()] == ["lo"]
        and not os.getenv("DISPLAY")
        and not os.getenv("DBUS_SESSION_BUS_ADDRESS")
    )


def until(t):
    left = t - nd.ms()
    if left > 0:
        time.sleep(left / 1000)


def notify(client, revision, total=99000, sku="WX-101"):
    import dbus

    return int(
        client.Notify(
            "OfferWatch",
            dbus.UInt32(0),
            "",
            f"OfferWatch   /   {sku}   ·   {revision}판",
            f"배송 포함   {total:,}원",
            dbus.Array([], signature="s"),
            dbus.Dictionary({"transient": dbus.Boolean(True)}, signature="sv"),
            dbus.Int32(2800),
            timeout=2,
        )
    )


def calibrate(s):
    blank = s.stable()
    s.templates = {blank: "blank"}
    for name, rev, total, sku in (
        ("a", 4, 99000, KEY[1]),
        ("b", 6, 99000, KEY[1]),
        ("won", 4, 99001, KEY[1]),
        ("sku", 4, 99000, "WX-102"),
        ("a", 4, 99000, KEY[1]),
    ):
        ref = notify(s.notify, rev, total, sku)
        token = s.stable(blank)
        need(s.templates.get(token, name) == name)
        s.templates[token] = name
        s.close(ref)
        need(s.stable(token) == blank)
    need(len(s.templates) == 5)
    return s.templates


def prepare(path, base, renew=False):
    if not renew:
        watch.start(path, demo.sheet(KEY, base, [1]), 100000, True)
    seq = [5, 6] if renew else [2, 3, 4]
    source = demo.sheet(KEY, base, seq).replace("94000,4000", "95000,4000")
    r = watch.sync(path, source)
    need(r["status"] == "ask")
    check = watch.confirm(
        path,
        {
            "ticket": r["ticket"],
            "scope": KEY,
            "revision": seq[-1],
            "unit": 95000,
            "fee": 4000,
            "available": True,
            "until": base + 40000,
            "checked": watch.now(),
        },
    )
    need(check["total"] == 99000)


def consume(path, message):
    with watch.local(path) as d:
        if watch.visible(d, watch.now()) != message:
            return False
        d["anchor"] = message["revision"]
        d["rows"] = d["rows"][-1:]
        d["ready"] = None
        d["pending"] = None
        return True


def worker():
    private()
    import dbus

    address, pid, dbname, index, policy, scene = json.loads(sys.stdin.readline())
    need(
        address.startswith("unix:path=/tmp/offer-screen-") and address.endswith("/bus")
    )
    need(policy in POLICIES and index in (0, 1) and scene in SCENES)
    path = Path(dbname)
    need(path.parent.parent == Path("/tmp") and path.parent.name.startswith("show-"))
    bus = dbus.bus.BusConnection(address)
    name = bus.get_name_owner(nd.SERVICE)
    dbusd = dbus.Interface(
        bus.get_object("org.freedesktop.DBus", "/org/freedesktop/DBus"),
        "org.freedesktop.DBus",
    )
    need(int(dbusd.GetConnectionUnixProcessID(name)) == pid)
    client = dbus.Interface(
        bus.get_object(name, "/org/freedesktop/Notifications"), nd.SERVICE
    )
    print("ok", flush=True)
    zero = int(sys.stdin.readline())

    def log(*values):
        print(json.dumps([nd.ms() - zero, *values]), flush=True)

    until(zero + (1900 if index else 100))
    deadline = zero + (2470 if scene == "late" else 3550)
    if deadline - nd.ms() <= 1000:
        log("late")
        return
    if policy == "seen":
        handle = receiver.claim(path, 1550)
        state = handle["status"]
        message = handle.get("message", {})
    else:
        message = watch.take(path) if policy == "take" else watch.inbox(path)
        state = message["status"]
    log("start", state, message.get("revision"))
    if message.get("status") != "ready":
        return
    if not index and scene in ("before", "late"):
        os.kill(os.getpid(), signal.SIGKILL)
    if policy == "seen":
        need(receiver.check(path, handle))
    ref = notify(client, message["revision"])
    path.with_suffix(f".{index}.ref").write_text(str(ref))
    log("sent", ref)
    if not index and scene == "after":
        os.kill(os.getpid(), signal.SIGKILL)
    if policy in ("timer", "reply"):
        if policy == "timer":
            until(nd.ms() + 1030)
        log("commit", consume(path, message))
    bus.close()


def launch(stack, s, path, policy, scene):
    procs = []
    for index in range(2):
        proc = stack.enter_context(
            subprocess.Popen(
                [
                    sys.executable,
                    "-B",
                    "-m",
                    "optional.catch_renew_show_live",
                    "worker",
                ],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                text=True,
            )
        )
        print(
            json.dumps(
                [
                    s.env["DBUS_SESSION_BUS_ADDRESS"],
                    s.processes[-1].pid,
                    str(path),
                    index,
                    policy,
                    scene,
                ]
            ),
            file=proc.stdin,
            flush=True,
        )
        procs.append(proc)
    return procs


def sweep(s, trace, zero):
    raw = s.snapshot()
    t = nd.ms() - zero
    k = s.templates.get(raw, "unknown")
    if k == "unknown":
        r = s.snapshot()
        if r in s.templates and nd.ms() - zero - t <= 4:
            k = s.templates[r]
    if not trace or trace[-1][0] != k:
        trace.append([k, [t]])
    elif trace[-1][1][-1] < t:
        trace[-1][1].append(t)
    return k


def attempt(screens, scene, turn):
    with ExitStack() as stack:
        tmp = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="show-")))
        base = watch.now() - 7200
        lanes = {}
        for i, policy in enumerate(POLICIES):
            s = screens[(i + turn) % 4]
            path = tmp / f"{policy}.db"
            prepare(path, base)
            if scene == "paused":
                s.pause(True)
            lanes[policy] = [
                s,
                path,
                launch(stack, s, path, policy, scene),
                {"frames": [], "closed": [], "approvals": []},
            ]
        for _, _, procs, _ in lanes.values():
            for proc in procs:
                need(proc.stdout.readline().strip() == "ok")
        zero = nd.ms() + 90
        for _, _, procs, _ in lanes.values():
            for proc in procs:
                print(zero, file=proc.stdin, flush=True)
        until(zero)
        done = set()
        owner = None
        samples = []
        end = 2470 if scene == "late" else 3550
        while nd.ms() - zero < end + 90:
            elapsed = nd.ms() - zero
            for event, when in (
                ("change", 485),
                ("close", 1460),
                ("enable", 1700),
                ("final", 3310),
            ):
                if elapsed < when or event in done:
                    continue
                done.add(event)
                for screen, path, _, row in lanes.values():
                    if event == "change" and scene in ("renew", "revoke"):
                        if scene == "renew":
                            prepare(path, base, True)
                        else:
                            watch.revoke(path)
                        row["change"] = nd.ms() - zero
                    if event == "enable" and scene == "paused":
                        screen.pause(False)
                    if event in ("close", "final") or (
                        event == "change" and scene in ("brief", "renew", "revoke")
                    ):
                        idx = int(event == "final")
                        file = path.with_suffix(f".{idx}.ref")
                        if file.exists() and all(x[0] != idx for x in row["closed"]):
                            ref = int(file.read_text())
                            screen.close(ref)
                            row["closed"].append([idx, nd.ms() - zero, ref])
            for label, (screen, path, _, row) in lanes.items():
                state = sweep(screen, row["frames"], zero)
                if label != "seen":
                    continue
                if elapsed < 1700 and scene == "blind":
                    continue
                if state not in ("a", "b"):
                    samples = []
                    owner = None
                    continue
                if owner is None:
                    with watch.local(path, readonly=True) as d:
                        owner = d.get("display", {}).get("current")
                if owner is None or owner["message"]["revision"] != (
                    4 if state == "a" else 6
                ):
                    samples = []
                    owner = None
                    continue
                stamp = watch.now()
                if samples and stamp - samples[-1] > 150:
                    samples = []
                if not samples or stamp > samples[-1]:
                    samples.append(stamp)
                if samples[-1] - samples[0] >= 1010:
                    data = receiver.finish(path, owner, samples)
                    row["approvals"].append(
                        [
                            nd.ms() - zero,
                            state,
                            data["status"],
                            samples[-1] - samples[0],
                            len(samples),
                        ]
                    )
                    if data["status"] == "confirmed":
                        need(receiver.receipt(path, owner["event"]) == data)
                    owner = None
                    samples = []
            time.sleep(0.009)
        result = {}
        for label, (s, path, procs, row) in lanes.items():
            log = []
            for i, proc in enumerate(procs):
                status = proc.wait(timeout=5)
                need(
                    status
                    == (
                        -signal.SIGKILL
                        if not i and scene in ("before", "late", "after")
                        else 0
                    )
                )
                log.append([status, [json.loads(line) for line in proc.stdout]])
            need(s.state() == "blank")
            row.update(commands=log, pending=watch.inbox(path).get("revision"))
            result[label] = row
        return {"scene": scene, "turn": turn, "by": result}


def run():
    private()
    os.umask(0o077)
    with ExitStack() as stack:
        screens = [stack.enter_context(nd.desktop()) for _ in POLICIES]
        data = {"cases": [], "screens": [calibrate(s) for s in screens]}
        for turn in range(4):
            for i in range(len(SCENES)):
                scene = SCENES[(i + 2 * turn) % len(SCENES)]
                row = attempt(screens, scene, turn)
                data["cases"].append(row)
                (OUT / f"{turn}-{scene}.json").write_text(json.dumps(row))
                print(
                    turn,
                    scene,
                    [(m, r["approvals"], r["pending"]) for m, r in row["by"].items()],
                    flush=True,
                )
        (OUT / "trial.json").write_text(json.dumps(data))
        print("OK", flush=True)


if __name__ == "__main__":
    if sys.argv[1:] == ["worker"]:
        worker()
    else:
        run()
