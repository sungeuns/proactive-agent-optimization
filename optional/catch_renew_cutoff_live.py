"""Synthetic prices and real independent subscription processes on virtual desktops."""

import json
import os
import sys
import tempfile
import time
from contextlib import ExitStack
from itertools import pairwise
from pathlib import Path

from tools import offerwatch_renew_sentry_app as app

from . import catch_renew_sentry_app as build
from . import catch_renew_sentry_live as prior

r, w, need = prior.r, prior.w, prior.need
SCENES = (
    ("steady", None, None),
    ("queued", 0, None),
    ("brief", 380, 380),
    ("enough", 1320, 1320),
    ("unscheduled", 380, None),
    ("premature", 380, 1320),
    ("extended", None, 380),
)
MODES = ("subscription", "read", "cutoff", "quick", "both")


def close(s, x, guard, ref, confirm=False):
    if "close" in x:
        return
    x["close"] = w.now()
    s.close(ref)
    x["closed"] = w.now()
    if not confirm:
        guard.stop("too-short")


def confirm(x, g):
    if not g.reason:
        points = max(
            (ts for label, ts in x["frames"] if label == "expected"),
            key=len,
            default=[],
        )
        result = g.finish(
            {
                "event": g.handle["event"],
                "owner": g.handle["owner"],
                "card": {
                    "revision": 3,
                    "currency": "KRW",
                    "sku": "CL-101",
                    "total": 100000,
                },
                "times": points,
            }
        )
        if result["status"] == "confirmed":
            x["evidence"] = [
                result[k] for k in ("first", "last", "count", "gap", "revision")
            ]
        x["done"] = w.now()


def trial(index, screens, exe, home):
    scene, offset, planned = SCENES[index % 7]
    d = {"scene": scene, "lanes": []}
    with ExitStack() as stack:
        lanes = []
        for i, s in enumerate(screens):
            folder = home / f"case-{index}-{i}"
            folder.mkdir(mode=0o700)
            key, file, db = app.example(folder, "63122", w.now())
            src = stack.enter_context(app.client.Source(exe, file))
            grant = app.show.claim(db, 6500)
            guard = app.client.Guard(db, grant, src)
            need(guard.check())
            mode = MODES[(i + index) % len(MODES)]
            x = {
                "mode": mode,
                "initial": guard.gate.current,
                "frames": [],
                "card": grant["message"],
            }
            s.pause(True)
            ref = r.display.notify(s.notify, 3, 100000, "CL-101")
            x["queued"] = prior.queue(s)
            need(x["queued"] == [1, 0, 1] and r.mark(x, s) == "blank")
            lanes.append((s, x, guard, ref, file))
            d["lanes"].append(x)

        target = d["target"] = w.now() + 220
        for _, x, _, _, file in lanes:
            t = w.now()
            expires = (
                target + planned
                if x["mode"] in ("cutoff", "both") and planned
                else t + 30000
            )
            x["before"] = [4, t, 96000, 4000, True, expires]
            app.publish(file, key, x["before"])

        def change():
            for _, x, _, _, file in lanes:
                t = w.now()
                x["after"] = [5, t, 96000, 4001, True, t + 30000]
                app.publish(file, key, x["after"])
                x["at"] = w.now()

        while w.now() < target:
            for _, _, g, _, _ in lanes:
                need(g.check())
            time.sleep(0.004)
        if offset == 0:
            change()
        for s, x, g, ref, file in lanes:
            x["check"] = w.now()
            if (
                not g.check(refresh=x["mode"] != "subscription")
                or g.gate.expires - w.now() < 1160
            ):
                close(s, x, g, ref)
            x["passed"] = w.now()
            x["limit"] = g.gate.expires
            x["paused"] = prior.queue(s)
        d["open"] = w.now()
        for s, x, _, _, _ in lanes:
            s.pause(False)
            x["opened"] = w.now()
        while w.now() < target + 1560:
            if offset and w.now() >= target + offset and "at" not in lanes[0][1]:
                change()
            for s, x, g, ref, _ in lanes:
                if "close" not in x:
                    if not g.check():
                        close(s, x, g, ref)
                    elif g.gate.expires - w.now() <= 110:
                        close(s, x, g, ref, True)
                label = r.mark(x, s)
                if (
                    "close" not in x
                    and x["mode"] in ("quick", "both")
                    and label == "expected"
                ):
                    ts = x["frames"][-1][1]
                    if (
                        ts[-1] - ts[0] >= 1000
                        and max(b - a for a, b in pairwise(ts)) <= 150
                    ):
                        close(s, x, g, ref, True)
                if label == "blank" and "close" in x:
                    confirm(x, g)
            time.sleep(0.006)
        for s, x, g, ref, _ in lanes:
            close(s, x, g, ref, True)
        time.sleep(0.035)
        for s, x, g, _, _ in lanes:
            need(r.mark(x, s) == "blank")
            confirm(x, g)
            x["end"] = w.now()
            x["result"] = g.reason
            x["reads"] = g.source.reads
            x["notifications"] = g.source.notifications
            x["empty"] = prior.queue(s)
            x["inbox"] = w.inbox(g.path)["status"]
        print(index, scene, [x["result"] for x in d["lanes"]], flush=True)
    return d


def run(part):
    import hashlib

    r.display.private()
    need(part in range(3))
    os.umask(0o077)
    with ExitStack() as stack:
        home = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        exe = home / build.APP.name
        exe.write_bytes(build.package())
        screens = [stack.enter_context(r.nd.desktop()) for _ in range(len(MODES))]
        for s in screens:
            s.pause(False)
            ref = r.display.notify(s.notify, 1, 99000, "TEST")
            time.sleep(0.22)
            s.close(ref)
        time.sleep(0.13)
        d = {
            "part": part,
            "app": hashlib.sha256(exe.read_bytes()).hexdigest(),
            "templates": r.calibrate(screens, 3),
            "cases": [],
        }
        for i in range(7):
            index = 7 * part + (i + part * 2) % 7
            c = trial(index, screens, exe, home)
            d["cases"].append(c)
            (r.OUT / (c["scene"] + ".json")).write_text(json.dumps(c))
        (r.OUT / "trial.json").write_text(json.dumps(d))
        print("OK", flush=True)


if __name__ == "__main__":
    run(int(sys.argv[1]))
