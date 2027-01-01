"""Independent native screen observations of Chromium waking without an open tab."""

import base64
import hashlib
import json
import os
import socket
import subprocess
import sys
import time
import zlib
from pathlib import Path

from . import catch_renew_doorbell_extension as ext
from . import native_display as nd
from .catch_renew_doorbell_delay import instrument

HERE = Path(__file__).resolve().parent


def need(ok):
    if not ok:
        raise RuntimeError("private lab failure")


def ms():
    return time.time_ns() // 1000000


def experiment(screen, child, mode):
    def get():
        row = child.stdout.readline()
        need(row)
        return json.loads(row)

    def send(**d):
        child.stdin.write(json.dumps(d) + "\n")
        child.stdin.flush()

    doc = get()
    blank = screen.stable()
    screen.templates = {blank: "blank"}
    doc["images"] = {"blank": base64.b64encode(zlib.compress(screen.pixels())).decode()}
    doc["files"] = ext.hashes()
    doc["cal"] = []
    doc["samples"] = []
    print(doc["engine"], file=sys.stderr)
    for key, total in (("exact", 100000), ("wrong", 100001), ("exact", 100000)):
        send(op="cal", total=total)
        need(get() == "cal")
        keyhash = screen.stable(blank)
        need(screen.templates.get(keyhash, key) == key)
        screen.templates[keyhash] = key
        doc["images"][key] = base64.b64encode(zlib.compress(screen.pixels())).decode()
        doc["cal"].append([key, keyhash])
        send(op="blank")
        need(get() and screen.stable(keyhash) == blank)
    doc["keys"] = screen.templates
    print(screen.templates, file=sys.stderr, flush=True)
    need(len(screen.templates) == 3)
    scenes = [
        (s, b, h, False)
        for s in ("crash", "clear", "queue")
        for h in (True, False)
        for b in ((False, True) if h else (True, False))
    ]
    scenes.extend((s, True, False, True) for s in ("gap", "steady", "cancel", "stock"))
    scenes.append(("idle", True, True, False))
    if mode == "--smoke":
        scenes = [scenes[k] for k in (0, 1, 12)]
    if mode.startswith("--lead"):
        lead = "slice" if mode == "--leadslice" else int(mode.removeprefix("--lead"))
        doc["lead"] = lead
        doc["worker"] = hashlib.sha256(
            instrument(ext.files(), lead)["worker.js"]
        ).hexdigest()
        scenes = [
            (s, True, h, False)
            for _ in range(3)
            for s in ("clear", "gap")
            for h in (True, False)
        ]
    for n, (scene, backup, html, ui) in enumerate(scenes):
        need(screen.stable() == blank)
        pause = scene == "queue"
        if pause:
            screen.pause(True)
        params = {"scene": scene, "backup": backup, "html": html, "ui": ui}
        if "lead" in doc:
            params["busy"] = (0, 1480, 1280)[n // 4]
        send(op="prep", **params)
        pre = get()
        start = pre["open"]
        zero = nd.ms() + start - ms()
        samples = []
        for target in range(0, 2241, 20):
            delta = zero + target - nd.ms()
            if delta > 0:
                time.sleep(delta / 1000)
            if pause and target >= 1940:
                screen.pause(False)
                pause = False
            if target == 520 and scene in ("queue", "crash"):
                send(op="break")
            samples.append([ms() - start, screen.state()])
        if scene in ("queue", "crash"):
            get()
        if mode == "--leadslice":
            time.sleep(0.4)
        send(op="end")
        end = get()
        doc["samples"].append(dict(index=n, frames=samples, **params, **pre, **end))
        print(
            n,
            scene,
            backup,
            html,
            end["status"],
            end["reason"],
            end["newWorker"],
            end["recovered"],
            sum(x == "exact" for t, x in samples),
            samples[-1],
            file=sys.stderr,
            flush=True,
        )
    send(op="close")
    child.stdin.close()
    child.wait(timeout=10)
    nd.must(child.returncode == 0, "exit")
    return doc


def main():
    need(
        Path.cwd() == Path("/lab")
        and not (
            {"DISPLAY", "DBUS_SESSION_BUS_ADDRESS", "WAYLAND_DISPLAY"}
            & os.environ.keys()
        )
        and socket.if_nameindex() == [(1, "lo")]
    )
    need(
        sys.argv[1:]
        in (["--measure"], ["--smoke"], ["--lead120"], ["--lead420"], ["--leadslice"])
    )
    os.umask(0o077)
    folder = Path("/tmp/extension")
    folder.mkdir()
    files = ext.files()
    if sys.argv[1].startswith("--lead"):
        files = instrument(
            files,
            "slice"
            if sys.argv[1] == "--leadslice"
            else int(sys.argv[1].removeprefix("--lead")),
        )
    for name, data in files.items():
        (folder / name).write_bytes(data)
    with nd.desktop() as screen:
        nd.WIDTH, nd.HEIGHT = 1024, 768
        with nd.desktop() as chrome:
            env = dict(
                chrome.env,
                DBUS_SESSION_BUS_ADDRESS=screen.env["DBUS_SESSION_BUS_ADDRESS"],
            )
            with subprocess.Popen(
                ["/runtime/node", HERE / "catch_renew_doorbell_close_live.cjs"],
                env=env,
                text=True,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
            ) as child:
                try:
                    doc = experiment(screen, child, sys.argv[1])
                finally:
                    if child.poll() is None:
                        child.kill()
    print(json.dumps(doc, separators=(",", ":")))


if __name__ == "__main__":
    main()
