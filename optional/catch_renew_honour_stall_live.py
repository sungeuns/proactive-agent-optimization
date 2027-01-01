"""Independent Xvfb frame observer. Does not query the DOM for scoring."""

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

from . import native_display as nd

nd.WIDTH, nd.HEIGHT = 1024, 768
METHODS = ("timer", "fixed", "early", "pulse")
SCENES = (
    "long",
    "long-busy",
    "short",
    "short-busy",
    "withdraw",
    "withdraw-busy",
    "background",
)
HERE = Path(__file__).resolve().parent


def ms():
    return time.time_ns() // 1000000


def need(ok):
    if not ok:
        raise RuntimeError("bad experiment state")


def experiment(screen, child, smoke):
    def send(**args):
        child.stdin.write(json.dumps(args) + "\n")
        child.stdin.flush()

    def get():
        row = child.stdout.readline()
        if not row:
            raise RuntimeError("no browser record")
        return json.loads(row)

    doc = get()
    print(doc, file=sys.stderr, flush=True)
    doc["images"] = {}
    doc["hashes"] = {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in (
            Path(__file__),
            HERE / "catch_renew_honour_stall_live.cjs",
            HERE / "native_display.py",
            HERE / "catch_renew_honour_stall_run.sh",
        )
    }

    def identify(buf):
        key = hashlib.sha256(buf).hexdigest()
        if key not in doc["images"]:
            doc["images"][key] = base64.b64encode(zlib.compress(buf, 6)).decode()
        return key

    def read():
        s = screen.pixels()
        ids = []
        for j in range(4):
            xy = offset + j * 68 * nd.WIDTH * 4
            region = s[xy : xy + 68 * nd.WIDTH * 4]
            # Crop the first 520 columns of each row, retain all red levels.
            ids.append(
                identify(
                    b"".join(
                        region[i : i + 520 * 4 : 4]
                        for i in range(2, len(region), nd.WIDTH * 4)
                    )
                )
            )
        return ids

    controls = doc["controls"] = {}
    for mode in ("correct", "wrong", "blank", "background", "again", "clear"):
        send(op="cal", mode="blank" if mode == "clear" else mode)
        state = get()
        print(mode, state, file=sys.stderr)
        need(state == ("hidden" if mode == "background" else "visible"))
        if not controls:
            data = screen.pixels()
            marker = bytes.fromhex("6b7c31")
            k = next(
                (
                    i
                    for i in range(0, len(data), 4)
                    if data[i : i + 3] == marker and data[i + 4 : i + 7] == marker
                ),
                None,
            )
            need(k is not None)
            x, y = k // 4 % nd.WIDTH, k // (nd.WIDTH * 4)
            print("origin", x, y, file=sys.stderr)
            need(x + 520 <= nd.WIDTH and y + 14 + 68 * 4 <= nd.HEIGHT)
            doc["origin"] = [x, y]
            offset = k + 14 * nd.WIDTH * 4
        val = read()
        time.sleep(0.03)
        need(val == read() and len(set(val)) == 1)
        controls[mode] = val[0]
    need(
        controls["correct"] == controls["again"]
        and controls["blank"] == controls["clear"]
        and len(set(controls.values())) == 4
    )
    print("calibrated", controls, file=sys.stderr, flush=True)
    doc["runs"] = []
    for rep in range(1 if smoke else 3):
        for scene in SCENES[:: -1 if rep == 1 else 1]:
            expiry = 1270 if scene.startswith("short") else 1640
            withdraw = scene.startswith("withdraw")
            block = (
                (1140 if withdraw else expiry - 340) if scene.endswith("busy") else 0
            )
            idx = (SCENES.index(scene) + rep) % 4
            order = METHODS[idx:] + METHODS[:idx]
            start = ms() + 160
            zero = time.monotonic_ns() // 1000000 + 160
            config = {
                "start": start,
                "order": order,
                "expiry": expiry,
                "withdraw": withdraw,
                "block": block,
                "background": scene == "background",
            }
            send(**config)
            timestamps = []
            while ms() - start < expiry + 495:
                t0 = ms() - start
                frame = read()
                t1 = ms() - start
                mono = time.monotonic_ns() // 1000000 - zero
                if not timestamps or timestamps[-1][0] != frame:
                    timestamps.append([frame, []])
                timestamps[-1][1].append([t0, t1, mono])
                time.sleep(0.008)
            meta = get()
            doc["runs"].append(
                dict(config=config, scene=scene, rep=rep, raw=timestamps, **meta)
            )
            print(
                rep,
                scene,
                len(timestamps),
                meta["log"]["closed"],
                meta["log"]["change"],
                file=sys.stderr,
                flush=True,
            )
            if smoke and scene == "long-busy":
                break
    send(op="end")
    child.stdin.close()
    need(child.wait(timeout=15) == 0)
    return doc


def main():
    need(
        Path.cwd() == Path("/lab")
        and os.environ.get("DISPLAY") is None
        and socket.if_nameindex() == [(1, "lo")]
    )
    need(sys.argv[1:] in (["--measure"], ["--smoke"]))
    os.umask(0o077)
    with (
        nd.desktop() as screen,
        subprocess.Popen(
            ["/runtime/node", HERE / "catch_renew_honour_stall_live.cjs"],
            env=screen.env,
            text=True,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
        ) as child,
    ):
        try:
            doc = experiment(screen, child, sys.argv[1] == "--smoke")
        finally:
            if child.poll() is None:
                child.kill()
    print(json.dumps(doc, separators=(",", ":")))


if __name__ == "__main__":
    main()
