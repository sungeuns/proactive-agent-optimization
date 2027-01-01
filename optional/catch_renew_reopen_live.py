"""Actual isolated stores, prices, cart checks and displays with controlled validity."""

import hashlib
import json
import os
import sys
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path

from tools import offerwatch_renew_reopen as app

from . import catch_renew_reopen_app as build
from . import catch_renew_reopen_cases as plan
from . import catch_renew_sentry_live as prior

r, w, need, f = prior.r, app.w, app.need, prior.f
zone, key = plan.WHERE, plan.KEY


def sleep(t):
    time.sleep(max(0, (t - w.now()) / 1000))


def trial(ask, exe, home, screens, head, i, scene):
    c = {
        "scene": scene,
        "head": head,
        "lanes": [],
        "templates": r.calibrate(screens, head + 4),
        "steps": [],
        "pages": {},
    }
    a, b, d, last = plan.path(scene)

    def edit(state):
        if state == "refresh":
            at = ask("capture", op="refresh")["at"]
        else:
            at = f.edit(ask, state)[0]
        body = f.read(ask)[zone]
        scope, rows = w.parse(body)
        need(scope == key and rows[-1][0] == head + len(c["steps"]) + 1)
        c["steps"].append([at, rows[-1]])
        return rows[head:]

    def send(h, x, op, profile, rows):
        docs = app.page(key, rows, profile)
        doc = docs[0]
        ref = f"{doc['revision']}-{profile}"
        need(c["pages"].setdefault(ref, doc) == doc)
        t = w.now()
        reply = h.request(op, docs=docs)
        x["calls"].append([t, op, ref, reply["status"], w.now()])
        return reply

    first = edit(a)
    with ExitStack() as stack:
        lanes = []
        for slot, screen in enumerate(screens):
            mode = plan.MODES[(slot + i) % len(screens)]
            p = home / f"{i}-{slot}.db"
            w.start(p, app.r.csv(key, first), 100000, True)
            h = stack.enter_context(r.Receiver(exe, p))
            need(h.request("read") == w.EMPTY)
            x = {"mode": mode, "calls": [], "frames": []}
            c["lanes"].append(x)
            lanes.append((screen, h, x))
        mid = edit(b)
        for _, h, x in lanes:
            if x["mode"] == "scout":
                need(send(h, x, "remember", "html", mid)["status"] == "stored")
        old = edit(d)
        end = c["cut"] = w.now() + 940
        old[-1] = old[-1][:5] + [end]
        for _, h, x in lanes:
            m = x["mode"]
            result = send(h, x, "defer", plan.profiles(m)[0], old)
            need(result == {"status": "wait", "at": end, "until": end + 5000})
            need(h.request("read") == w.EMPTY)
            if scene == "revoked":
                need(h.request("revoke")["status"] == "revoked")
            x["crash"] = h.crash()

        def publish():
            fresh = edit("refresh" if last == d else last)
            fresh[2] = old[-1]
            fresh[3] = fresh[3][:5] + [end + 5000]
            if scene == "silent":
                c["miss"] = ask("capture", op="miss", state=plan.lab.B)["at"]
            c["published"] = w.now()
            return fresh

        current = old
        if scene not in ("late", "overdue", "missing"):
            current = publish()
        if scene == "offline":
            sleep(end + 350)
        for _, h, x in lanes:
            stack.enter_context(h)
        for _, h, x in lanes:
            x["boot"] = h.request("due")["status"]
            x["restart"] = w.now()
        pending = []

        def attempt(second):
            for _, h, x in lanes:
                mode = x["mode"]
                if (
                    mode == "stop"
                    or (mode == "wait" and not second)
                    or (mode == "once" and second)
                    or (scene == "offline" and second and mode != "wait")
                ):
                    continue
                if h.request("due")["status"] != "due":
                    continue
                reply = send(h, x, "refresh", plan.profiles(mode)[1], current)
                if reply["status"] == "ask":
                    pending.append((x, h, reply))

        sleep(end)
        attempt(False)
        if scene == "late":
            current = publish()
        sleep(end + 800)
        attempt(True)
        if scene == "overdue":
            current = publish()
        if pending:
            g = c["guest"] = ask("clerk", op="guest", zip=zone)
            code, u, fee, total = g["cart"]
            need(code == 201 and u + fee == total)
            for x, h, item in pending:
                answer = h.request(
                    "quote",
                    cart={
                        "scope": key,
                        "ticket": item["ticket"],
                        "revision": item["revision"],
                        "checked": g["finish"],
                        "unit": u,
                        "fee": fee,
                        "available": True,
                        "until": end + 5000,
                    },
                )
                x["cart"] = answer["status"]
        ready = []
        for s, h, x in lanes:
            msg = h.request("claim", ttl=4200)
            x["claim"] = msg["status"]
            if msg["status"] == "claimed":
                x["card"] = msg["message"]
            else:
                need(msg["status"] == "empty")
                msg = None
            ready.append((s, h, x, msg))
        c["start"] = w.now()
        r.show_all(ready, end + 5000)
        c["done"] = w.now()
        c["truth"] = ask("clerk", op="guest", zip=zone)
        for s, h, x, m in ready:
            need(prior.queue(s) == [0, 0, 0])
            x["after_due"] = h.request("due")["status"]
            if x.get("ack") == "confirmed":
                x["duplicate"] = h.request(
                    "refresh", docs=app.page(key, current, "marked")
                )["status"]
        c["final"] = f.read(ask)[zone]
        print(
            scene,
            [x["mode"] for x in c["lanes"] if x.get("ack") == "confirmed"],
            c["done"] - end,
            flush=True,
        )
    return c


def run(rep):
    r.display.private()
    need(rep in (0, 1, 2))
    os.umask(0o077)
    with ExitStack() as stack:
        home = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        exe = home / build.APP.name
        exe.write_bytes(build.package())
        ask = stack.enter_context(r.store())
        doc = {
            "rep": rep,
            "versions": ask("versions"),
            "app": hashlib.sha256(exe.read_bytes()).hexdigest(),
            "initial": ask("clerk", op="setup"),
            "cases": [],
        }
        screens = [stack.enter_context(r.nd.desktop()) for _ in plan.MODES]
        for s in screens:
            s.pause(False)
            ref = r.display.notify(s.notify, 1, 99000, "TEST")
            time.sleep(0.125)
            s.close(ref)
        time.sleep(0.15)
        head = 0
        scenes = plan.SCENES if rep == 0 else plan.SCENES[::-1]
        if rep == 2:
            scenes = ("early", "late", "offline", "blocked", "silent")
        for j, scene in enumerate(scenes):
            c = trial(ask, exe, home, screens, head, j + rep * 3, scene)
            head += len(c["steps"])
            doc["cases"].append(c)
            (r.OUT / (scene + ".json")).write_text(json.dumps(c))
        doc["end"] = ask("clerk", op="close")
        (r.OUT / "trial.json").write_text(json.dumps(doc))
        print("OK", flush=True)


if __name__ == "__main__":
    run(int(sys.argv[1]))
