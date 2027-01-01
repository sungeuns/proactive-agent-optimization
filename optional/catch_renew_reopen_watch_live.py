"""Two scheduled visits, local file polling and One Sentry subscription."""

import hashlib
import json
import os
import sys
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path

from tools import offerwatch_renew_reopen_watch as host
from tools import offerwatch_renew_sentry_app as seller

from . import catch_renew_cutoff_live as prior
from . import catch_renew_sentry_app as build

r, w, need, app = prior.r, host.w, host.need, host.app
KEY = ["PocketLab", "CL-101", "63122"]
TIMES = {
    "front": [0, 800],
    "mid": [0, 1650],
    "back": [0, 3300],
    "two": [1650, 3300],
    "poll": list(range(0, 5000, 100)),
    "listen": [],
}
SCENES = {
    "short": (-120, 1500),
    "middle": (1500, 3100),
    "tail": (3100, 4750),
    "long": (-120, 5000),
    "missing": (None, None),
    "higher": (1500, 4750),
    "revoked": (1500, 4750),
}


def trial(seq, scene, screens, root, exe):
    start, limit = SCENES[scene]
    d = {"scene": scene, "lanes": []}
    t = w.now()
    rows = [
        [i, t - 4000 + 1000 * i, unit, 4000, True, t + 20000]
        for i, unit in enumerate([95000, 100000, 96000], 1)
    ]
    base = root / scene
    base.mkdir(mode=0o700)
    file = base / "region.csv"
    for i in range(len(screens)):
        w.start(base / f"{i}.db", app.r.csv(KEY, rows[:1]), 100000, True)
    cut = d["cut"] = w.now() + 600
    rows[-1][-1] = cut
    d["initial"] = rows
    seller.publish(file, KEY, rows[-1])
    with host.Source(exe, file) as src:
        lanes = []
        for i, s in enumerate(screens):
            db = base / f"{i}.db"
            mode = tuple(TIMES)[(seq + i) % len(screens)]
            need(app.defer(db, app.page(KEY, rows, "marked"))["status"] == "wait")
            x = {"mode": mode, "frames": [], "reads": []}
            d["lanes"].append(x)
            need(r.mark(x, s) == "blank")
            lanes.append((s, x, host.Listen(db, src)))
        d["begin"] = w.now()
        need(d["begin"] < cut - 120)
        while w.now() < cut + 5000:
            delta = w.now() - cut
            if scene == "revoked" and "revoked" not in d and delta >= 850:
                for _, _, a in lanes:
                    w.revoke(a.path)
                d["revoked"] = w.now()
            if start is not None and delta >= start and "at" not in d:
                row = [4, w.now(), 96000, 4000 + (scene == "higher"), True, cut + limit]
                seller.publish(file, KEY, row)
                d["new"] = row
                d["at"] = w.now()

            for s, x, a in lanes:
                mode = x["mode"]
                if "stop" not in x and w.now() >= cut:
                    decision = None
                    before = w.now()
                    if (
                        scene == "revoked"
                        and "revoked" in d
                        and app.due(a.path)["status"] == "revoked"
                    ):
                        decision = {"status": "revoked"}
                    elif mode == "listen":
                        prev = src.reads
                        decision = a.poll()
                        if src.reads > prev:
                            x["reads"].append([before, a.last[0], w.now()])
                    else:
                        i = len(x["reads"])
                        schedule = TIMES[mode]
                        if i < len(schedule) and before >= cut + schedule[i]:
                            key, csv_rows, _ = seller.client.seller.load(file)
                            row = csv_rows[-1]
                            decision = a.accept(key, row)
                            x["reads"].append([before, row[0], w.now()])
                            if not decision and i == len(schedule) - 1:
                                decision = {"status": "exhausted"}
                    if decision:
                        x["stop"] = decision["status"]
                        if x["stop"] == "ask":
                            cart = {
                                "scope": KEY,
                                "revision": 4,
                                "ticket": decision["ticket"],
                                "checked": w.now(),
                                "unit": 96000,
                                "fee": 4000,
                                "available": True,
                                "until": cut + limit,
                            }
                            msg = app.answer(a.path, {"op": "quote", "cart": cart})
                            need(msg["status"] == "ready")
                            grant = app.r.show.claim(a.path, 2500)
                            need(grant["status"] == "claimed")
                            x["card"] = grant["message"]
                            x["send"] = w.now()
                            a.ref = r.display.notify(
                                s.notify, msg["revision"], msg["total"], msg["sku"]
                            )
                            a.grant = grant
                label = r.mark(x, s)
                if "send" in x and "close" not in x:
                    stamps = x["frames"][-1][1]
                    enough = label == "expected" and stamps[-1] - stamps[0] >= 1000
                    if enough or w.now() >= cut + limit - 100:
                        s.close(a.ref)
                        x["close"] = w.now()
                if label == "blank" and "close" in x and "ack" not in x:
                    stamps = max(
                        (ts for state, ts in x["frames"] if state == "expected"),
                        key=len,
                        default=[],
                    )
                    result = app.r.show.finish(a.path, a.grant, stamps)
                    x["done"] = w.now()
                    x["ack"] = result["status"]
                    if x["ack"] == "confirmed":
                        x["proof"] = [
                            result[k]
                            for k in ("revision", "first", "last", "count", "gap")
                        ]
            time.sleep(0.007)
        for s, x, a in lanes:
            need(r.mark(x, s) == "blank" and prior.prior.queue(s) == [0, 0, 0])
            x["after"] = w.inbox(a.path)["status"]
        d["updates"] = src.notifications
        d["count"] = src.reads
        d["end"] = w.now()
        print(
            scene,
            [
                (x["mode"], len(x["reads"]), x.get("ack", x.get("stop")))
                for x in d["lanes"]
            ],
            flush=True,
        )
        return d


def run(rep):
    r.display.private()
    need(rep in (0, 1))
    os.umask(0o077)
    with ExitStack() as stack:
        home = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        exe = home / build.APP.name
        exe.write_bytes(build.package())
        screens = [stack.enter_context(r.nd.desktop()) for _ in TIMES]
        for s in screens:
            s.pause(False)
            ref = r.display.notify(s.notify, 1, 99000, "TEST")
            time.sleep(0.15)
            s.close(ref)
        time.sleep(0.2)
        d = {
            "rep": rep,
            "app": hashlib.sha256(exe.read_bytes()).hexdigest(),
            "templates": r.calibrate(screens, 4),
            "cases": [],
        }
        for j, scene in enumerate(tuple(SCENES)[:: (-1 if rep else 1)]):
            c = trial(j + 3 * rep, scene, screens, home, exe)
            d["cases"].append(c)
            (r.OUT / (scene + ".json")).write_text(json.dumps(c))
        (r.OUT / "trial.json").write_text(json.dumps(d))
        print("OK", flush=True)


if __name__ == "__main__":
    run(int(sys.argv[1]))
