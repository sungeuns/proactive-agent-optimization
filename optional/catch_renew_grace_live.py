"""Preplanned fallback budget and observer-exit experiment on four private screens."""

import hashlib
import json
import os
import select
import signal
import sqlite3
import sys
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path

from optional.catch_renew_gate_live import (
    OUT,
    api,
    lab,
    meter,
    nd,
    need,
    observe,
    send,
    spawn,
    watch,
)

MODES = ("seen", "arm", "grace", "withdraw")
SCENES = ("normal", "blind", "crash", "slow", "short", "edge", "drift", "crash_drift")
MISSING = ("blind", "short", "edge", "drift")
CRASH = ("crash", "crash_drift")


def wait_budget(mode, index, end):
    if mode == "arm":
        return 120
    if mode in ("grace", "withdraw") and not index and end - 1900 >= 1250:
        return 250
    return 0


def attempt(screens, scene, turn):
    with ExitStack() as stack:
        base = watch.now() - 7200
        lanes = {}
        end = {"edge": 3150, "short": 2470}.get(scene, 3550)
        wake = 2700 if scene in ("drift", "crash_drift") else 1900
        for j, mode in enumerate(MODES):
            screen = screens[(turn + j) % 4]
            # Each witness opens a separate local arm/seen ledger. The host
            # varies the scheduling rule, never the observer implementation.
            home = Path(
                stack.enter_context(tempfile.TemporaryDirectory(prefix="gate-"))
            )
            path = home / ("seen.db" if mode == "seen" else "arm.db")
            lab.prepare(path, base)

            obs = [
                None if i == 0 and scene in MISSING else spawn(stack, screen, path)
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
                    if clock() < (wake if i else 100):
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
                    budget = wait_budget(mode, i, end)
                    if (
                        mode == "withdraw"
                        and budget
                        and proc
                        and "sent" in step
                        and "closed" not in step
                        and proc.poll() == -signal.SIGKILL
                    ):
                        step["exit_seen"] = clock()
                        screen.close(step["sent"][2])
                        step["closed"] = clock()
                    if "sent" not in step and "release" not in step:
                        reply = step.get("reply")
                        armed = (
                            reply
                            and reply[3]
                            and reply[2] == "blank"
                            and clock() - step["request"] <= budget
                        )
                        if not budget or armed:
                            need(api.check(path, h) and end - clock() > 1000)
                            before = clock()
                            ref = lab.notify(screen.notify, h["message"]["revision"])
                            step["sent"] = [before, clock(), ref]
                        elif clock() - step["request"] >= budget:
                            need(api.release(path, h))
                            step["release"] = clock()
                    if (
                        not i
                        and scene in CRASH
                        and "sent" in step
                        and "reply" in step
                        and "kill" not in step
                    ):
                        proc.kill()
                        need(proc.wait(timeout=3) == -signal.SIGKILL)
                        step["kill"] = clock()
                    close = min(3310, end - 100) if i else 1460
                    if clock() >= close and "sent" in step and "closed" not in step:
                        screen.close(step["sent"][2])
                        step["closed"] = clock()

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
    run()
