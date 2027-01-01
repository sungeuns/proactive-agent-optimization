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

from . import native_display as nd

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
    doc["hash"] = {
        name.name: hashlib.sha256(name.read_bytes()).hexdigest()
        for name in [
            HERE / "catch_renew_doorbell_live.cjs",
            HERE.parent / "tools" / "offerwatch_renew_encore.js",
            HERE.parent / "tools" / "offerwatch_renew_doorbell.js",
        ]
    }
    doc["cal"] = []
    doc["samples"] = []
    print(doc["engine"], file=sys.stderr)

    def reset(active=False):
        send(op="reset", active=active)
        old = get()["old"]
        need(screen.stable() == blank)
        return old

    for key, price in (("exact", 100000), ("wrong", 100001), ("exact", 100000)):
        send(op="cal", value=price)
        result = get()
        need(result["items"] == [[f"Mug · {price:,}원", "OfferWatch"]])
        f = screen.stable(blank)
        need(f != blank and screen.templates.get(f, key) == key)
        screen.templates[f] = key
        doc["images"][key] = base64.b64encode(zlib.compress(screen.pixels())).decode()
        doc["cal"].append([key, f, result])
        need(reset() == 1)
    doc["keys"] = screen.templates
    print(screen.templates, file=sys.stderr, flush=True)
    need(len(screen.templates) == 3)
    arms = [(kind, h) for kind in ("now", "last", "both") for h in (True, False)]
    cases = []
    for i, scene in enumerate(("clear", "gap", "late", "steady", "off", "stock")):
        cases.extend((scene, *arm) for arm in arms[:: 1 if i % 2 == 0 else -1])
    for scene in ("repeat", "blocked", "crash"):
        cases.extend((scene, "both", h) for h in (False, True))
    if mode == "--smoke":
        cases = [cases[4], cases[6], cases[39], cases[41]]
    for i, (scene, kind, html) in enumerate(cases):
        old = reset(scene != "off")
        params = {"scene": scene, "kind": kind, "html": html}
        send(op="prep", **params)
        pre = get()
        start = pre["start"]
        zero = nd.ms() + start - ms()
        pause = scene == "blocked"
        if pause:
            screen.pause(True)
        send(op="run", **params)
        samples = []
        for target in range(0, 2141, 20):
            delta = zero + target - nd.ms()
            if delta > 0:
                time.sleep(delta / 1000)
            if pause and target >= 800:
                screen.pause(False)
                pause = False
            samples.append([ms() - start, screen.state()])
        action = get()
        send(op="end")
        end = get()
        doc["samples"].append(
            {"i": i, "old": old, **params, **pre, **action, **end, "frames": samples}
        )
        print(
            i,
            scene,
            kind,
            html,
            action["result"]["status"],
            end["closed"] and end["closed"] - start,
            len([s for t, s in samples if s == "exact"]),
            samples[-1],
            file=sys.stderr,
            flush=True,
        )
    reset()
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
    need(sys.argv[1:] in (["--measure"], ["--smoke"]))
    os.umask(0o077)
    with nd.desktop() as screen:
        nd.WIDTH, nd.HEIGHT = 1024, 768
        with nd.desktop() as chrome:
            env = dict(
                chrome.env,
                DBUS_SESSION_BUS_ADDRESS=screen.env["DBUS_SESSION_BUS_ADDRESS"],
            )
            with subprocess.Popen(
                ["/runtime/node", HERE / "catch_renew_doorbell_live.cjs"],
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
