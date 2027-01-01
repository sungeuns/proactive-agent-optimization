"""Private Xvfb recorder. Never accept display, session, content or command inputs."""

import json
import select
import subprocess
import time
from concurrent.futures import ProcessPoolExecutor
from contextlib import contextmanager
from multiprocessing import get_context
from unittest.mock import patch

from . import native_display as native

IGNORE = """
[isolated_expiry_override]
    appname = "OfferWatch"
    override_dbus_timeout = 0
"""
TK = r"""
import sys,time,tkinter as tk
root=tk.Tk()
root.withdraw()
root.overrideredirect(True)
root.geometry("560x118+30+22")
tk.Label(root,text="OfferWatch   /   isolated trial\nSynthetic total   90,000 KRW",bg="#152844",fg="#F5F8FF",font=("Sans",18)).pack(expand=True,fill="both")
def finish():
    root.withdraw()
    root.update()
    root.quit()
root.update()
print(root.tk.call("info","patchlevel"),flush=True)
for line in sys.stdin:
    command=line.strip()
    if command=="clear":
        finish()
    else:
        root.deiconify()
        root.update()
    print("ok",flush=True)
    if command not in ("show","clear"):
        duration,fault=command.split()
        root.after(int(duration),finish)
        if fault=="stall":
            root.after(int(duration)-100,lambda:time.sleep(.450))
        root.mainloop()
root.destroy()
"""


def need(ok):
    if not ok:
        raise ValueError("Isolated display trial unavailable")


def now():
    return time.monotonic_ns() // 1000


@contextmanager
def tk_panel(screen):
    with subprocess.Popen(
        ["/usr/bin/python3", "-I", "-B", "-c", TK],
        env=screen.env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ) as proc:

        def line():
            need(select.select([proc.stdout], [], [], 3)[0])
            return proc.stdout.readline().strip()

        def issue(command):
            proc.stdin.write(command + "\n")
            proc.stdin.flush()
            need(line() == "ok")

        try:
            version = line()
            blank = screen.stable()
            for _ in range(2):
                issue("show")
                value = screen.stable(blank)
                if screen.templates:
                    need(value in screen.templates)
                screen.templates = {blank: "blank", value: "exact"}
                issue("clear")
                need(screen.stable(value) == blank)
            yield version, issue
        finally:
            proc.terminate()


def trace(screen, kind, duration, issue):
    paused = kind == "queue"
    if paused:
        screen.pause(True)
    need(screen.state() == "blank")
    start = now()
    if issue:
        issue(f"{duration} {kind}")
        ident = None
    else:
        ident = screen.send("exact", duration)
    ack = now() - start
    resume = None
    frames = []
    while True:
        if paused and resume is None and now() - start >= 250000:
            before = now() - start
            screen.pause(False)
            resume = [before, now() - start]
        a = now() - start
        label = screen.state()
        b = now() - start
        frames.append([a, b, label[0]])
        if a >= (duration + 600) * 1000:
            break
        time.sleep(0.009)
    cleanup = frames[-1][2] != "b"
    if cleanup:
        if issue:
            issue("clear")
        else:
            screen.close(ident)
    need(
        screen.stable() == next(k for k, v in screen.templates.items() if v == "blank")
    )
    return {
        "case": kind,
        "requested": duration,
        "ack": ack,
        "resume": resume,
        "frames": frames,
        "cleanup": cleanup,
    }


def lane(name):
    config = native.CONFIG + (IGNORE if name == "override" else "")
    with patch.object(native, "CONFIG", config), native.desktop() as screen:
        if name == "tk":
            with tk_panel(screen) as (version, issue):
                rows = [
                    trace(screen, kind, d, issue)
                    for kind, count in (("owned", 3), ("stall", 2))
                    for _ in range(count)
                    for d in (570, 3500)
                ]
        else:
            screen.calibrate()
            app, _, version, _ = screen.notify.GetServerInformation(timeout=2)
            need(str(app).lower() == "dunst")
            settings = (
                (("override", 2),)
                if name == "override"
                else (("normal", 3), ("queue", 2))
            )
            rows = [
                trace(screen, kind, d, None)
                for kind, count in settings
                for _ in range(count)
                for d in (570, 3500)
            ]
        return {
            "version": str(version),
            "templates": {v: k for k, v in screen.templates.items()},
            "rows": rows,
        }


def measure():
    lanes = ("dunst", "override", "tk")
    with ProcessPoolExecutor(3, mp_context=get_context("spawn")) as pool:
        return dict(zip(lanes, pool.map(lane, lanes), strict=True))


if __name__ == "__main__":
    print(json.dumps(measure(), separators=(",", ":")))
