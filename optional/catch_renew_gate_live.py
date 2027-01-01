"""Synthetic private Xvfb screens. The witness and independent meter sample separately."""

import hashlib
import json
import mmap
import os
import select
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path

from optional import catch_renew_show_live as lab

nd, watch, api, need = lab.nd, lab.watch, lab.receiver, lab.need
MODES = ("seen", "arm")
SCENES = ("normal", "blind", "crash", "paused", "brief", "short", "slow")
DELTA = 120
OUT = Path("/out")


def meter():
    return {"frames": [], "uncertain": []}


def observe(screen, series, zero):
    def read():
        a = nd.ms() - zero
        pixels = screen.pixels()
        b = nd.ms() - zero
        return [a, b, hashlib.sha256(pixels).hexdigest() if b - a <= 4 else "gap"]

    t0, t, h = read()
    if h not in screen.templates:
        attempts = [[t0, t, h], read(), read()]
        fixed = (
            attempts[2][1] - t0 <= 8
            and attempts[1][2] == attempts[2][2]
            and attempts[2][2] in screen.templates
        )
        series["uncertain"].append([attempts, fixed])
        if fixed:
            _, t, h = attempts[-1]
    runs = series["frames"]
    if not runs or runs[-1][0] != h:
        runs.append([h, []])
    runs[-1][1].append(t)
    return t, screen.templates.get(h, "unknown")


def witness():
    lab.private()
    filename, db, templates = json.loads(sys.stdin.readline())
    source, path = Path(filename), Path(db)
    need(
        source.parent.parent == Path("/tmp")
        and source.parent.name.startswith("offer-screen-")
        and source.name == "Xvfb_screen0"
        and source == source.resolve()
    )
    need(
        path.parent.parent == Path("/tmp")
        and path.parent.name.startswith("gate-")
        and path == path.resolve()
        and path.name in ("seen.db", "arm.db")
    )
    with (
        source.open("rb") as f,
        mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as buffer,
    ):
        screen = nd.Screen({}, buffer, None, None, ())
        screen.templates = templates
        need(screen.state() == "blank")
        print("ready", flush=True)
        task = json.loads(sys.stdin.readline())
        if task is None:
            return
        zero, wall, handle, stop, slow = task
        if slow:
            time.sleep(0.2)
        series = meter()
        t, label = observe(screen, series, zero)
        live = api.check(path, handle)
        print(
            json.dumps([handle["event"], handle["owner"], t, label, live]), flush=True
        )
        samples = []
        receipt = None
        while live and nd.ms() - zero < stop:
            time.sleep(0.009)
            _, label = observe(screen, series, zero)
            when = watch.now()
            if label != "a" or (samples and not 0 < when - samples[-1] <= 150):
                samples = []
            if label == "a":
                samples.append(when)
            if samples and samples[-1] - samples[0] >= 1005:
                result = api.finish(path, handle, samples)
                need(
                    result["status"] == "confirmed"
                    and result == api.receipt(path, handle["event"])
                )
                receipt = [
                    nd.ms() - zero,
                    result["revision"],
                    result["first"] - wall,
                    result["last"] - wall,
                    result["count"],
                    result["gap"],
                ]
                break
        print(
            json.dumps(
                {
                    "series": series,
                    "samples": [x - wall for x in samples],
                    "receipt": receipt,
                }
            ),
            flush=True,
        )


def send(pipe, obj):
    pipe.write((json.dumps(obj, separators=(",", ":")) + "\n").encode())
    pipe.flush()


def spawn(stack, screen, path):
    child = stack.enter_context(
        subprocess.Popen(
            [sys.executable, "-B", "-m", "optional.catch_renew_gate_live", "witness"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            bufsize=0,
        )
    )

    def stop():
        if child.poll() is None:
            child.kill()
            child.wait(timeout=3)

    stack.callback(stop)
    send(
        child.stdin,
        [
            str(Path(screen.env["XDG_RUNTIME_DIR"]) / "Xvfb_screen0"),
            str(path),
            screen.templates,
        ],
    )
    return child


def attempt(screens, scene, turn):
    with ExitStack() as stack:
        home = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="gate-")))
        base = watch.now() - 7200
        lanes = {}
        end = 2470 if scene == "short" else 3550
        for j, mode in enumerate(MODES):
            screen = screens[(turn + j) % 2]
            path = home / (mode + ".db")
            lab.prepare(path, base)
            if scene == "paused":
                screen.pause(True)
            obs = [
                None
                if i == 0 and scene in ("blind", "short")
                else spawn(stack, screen, path)
                for i in range(2)
            ]
            lanes[mode] = (
                screen,
                path,
                obs,
                [None, None],
                {"meter": meter(), "steps": [{}, {}]},
            )
        for _, _, workers, _, _ in lanes.values():
            for proc in workers:
                if proc:
                    need(
                        select.select([proc.stdout], [], [], 5)[0]
                        and proc.stdout.readline() == b"ready\n"
                    )
        zero = nd.ms() + 80
        wall = watch.now() + 80

        def clock():
            return nd.ms() - zero

        lab.until(zero)
        while clock() < end + 95:
            for mode, (screen, path, obs, handles, lane) in lanes.items():
                for i, step in enumerate(lane["steps"]):
                    if clock() < (1900 if i else 100):
                        continue
                    proc = obs[i]
                    if not step:
                        step["start"] = clock()
                        h = (
                            {"status": "late"}
                            if end - clock() <= 1000
                            else api.claim(path, 1550)
                        )
                        step["state"] = h["status"]
                        step["request"] = clock()
                        if step["state"] == "claimed":
                            handles[i] = h
                            need(
                                h["message"]["revision"] == 4
                                and h["message"]["total"] == 99000
                            )
                            if i:
                                need(
                                    handles[0]["event"] == h["event"]
                                    and handles[0]["owner"] != h["owner"]
                                )
                            if proc:
                                send(
                                    proc.stdin,
                                    [
                                        zero,
                                        wall,
                                        h,
                                        3400 if i else 1580,
                                        scene == "slow" and not i,
                                    ],
                                )
                        elif proc:
                            send(proc.stdin, None)
                    if step["state"] != "claimed":
                        continue
                    h = handles[i]
                    if (
                        proc
                        and "reply" not in step
                        and select.select([proc.stdout], [], [], 0)[0]
                    ):
                        event, owner, t, label, valid = json.loads(
                            proc.stdout.readline()
                        )
                        need(event == h["event"] and owner == h["owner"])
                        step["reply"] = [t, clock(), label, valid]
                    if "sent" not in step and "release" not in step:
                        reply = step.get("reply")
                        armed = (
                            reply
                            and reply[3]
                            and reply[2] == "blank"
                            and clock() - step["request"] <= DELTA
                        )
                        if mode == "seen" or armed:
                            need(api.check(path, h) and end - clock() > 1000)
                            before = clock()
                            ref = lab.notify(screen.notify, h["message"]["revision"])
                            step["sent"] = [before, clock(), ref]
                        elif clock() - step["request"] >= DELTA:
                            need(api.release(path, h))
                            step["release"] = clock()
                    if (
                        not i
                        and scene == "crash"
                        and "sent" in step
                        and "reply" in step
                        and "kill" not in step
                    ):
                        proc.kill()
                        need(proc.wait(timeout=3) == -signal.SIGKILL)
                        step["kill"] = clock()
                    close = 3310 if i else 485 if scene == "brief" else 1460
                    if clock() >= close and "sent" in step and "closed" not in step:
                        screen.close(step["sent"][2])
                        step["closed"] = clock()
                if scene == "paused" and clock() >= 1700 and "resume" not in lane:
                    screen.pause(False)
                    lane["resume"] = clock()
                observe(screen, lane["meter"], zero)
            time.sleep(0.009)

        result = {}
        for mode, (screen, path, obs, _, lane) in lanes.items():
            need(screen.state() == "blank")
            for proc, step in zip(obs, lane["steps"], strict=True):
                if proc is None:
                    step["exit"] = None
                    continue
                tail, _ = proc.communicate(timeout=5)
                step["exit"] = proc.returncode
                if "kill" in step:
                    need(not tail and proc.returncode == -signal.SIGKILL)
                elif step["state"] == "claimed":
                    need(proc.returncode == 0)
                    step["observer"] = json.loads(tail)
                else:
                    need(proc.returncode == 0 and not tail)
            lane["pending"] = watch.inbox(path).get("revision")
            result[mode] = lane
        return {"scene": scene, "turn": turn, "by": result}


def run():
    lab.private()
    os.umask(0o077)
    with ExitStack() as stack:
        screens = [stack.enter_context(nd.desktop()) for _ in MODES]
        data = {
            "screens": [lab.calibrate(s) for s in screens],
            "cases": [],
            "sqlite": sqlite3.sqlite_version,
            "python": sys.version.split()[0],
            "binaries": {
                k: hashlib.sha256(Path(nd.binary(k)).read_bytes()).hexdigest()
                for k in ("dunst", "Xvfb")
            },
        }
        for turn in range(4):
            for i in range(len(SCENES)):
                scene = SCENES[(i + 2 * turn) % len(SCENES)]
                row = attempt(screens, scene, turn)
                data["cases"].append(row)
                (OUT / f"{turn}-{scene}.json").write_text(json.dumps(row))
                print(turn, scene, [row["by"][m]["pending"] for m in MODES], flush=True)
        (OUT / "trial.json").write_text(json.dumps(data))
        print("OK", flush=True)


if __name__ == "__main__":
    if sys.argv[1:] == ["witness"]:
        witness()
    else:
        run()
