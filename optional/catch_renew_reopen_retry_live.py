"""Time two public reads, a real guest cart and a synthetic screen in isolation."""

import hashlib
import json
import os
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path

from tools import offerwatch_renew_sentry_app as publisher

from . import catch_renew_reopen_live as lab
from . import catch_renew_reopen_plus_app as receiver
from . import catch_renew_sentry_app as seller

app, w, need, r = lab.app, lab.w, lab.need, lab.r
KEY, ZONE = lab.key, lab.zone
SCENES = {
    "early": 150,
    "short": 350,
    "overdue": 1150,
    "later": 2070,
    "tail": 3100,
    "missing": None,
    "silent": 1150,
    "repeat": 1150,
    "revoked": 1150,
}
FIXED = {"front": (0, 800), "middle": (0, 1650), "back": (0, 2800)}
SHIFTED = {
    "pair": (800, 3250),
    "spend": (1200, 3250),
    "close": (300, 1650),
    "wide": (300, 3250),
}
ENDS = {"short": 2450, "brief": 1700, "gap": 3100}


def observe(screen, host, rec, active, until):
    label = r.mark(rec, screen)
    if "send" not in rec or "ack" in rec:
        return
    handle, ref = active[screen]
    ts = rec["frames"][-1][1]
    if "close" not in rec:
        if (label == "expected" and ts[-1] - ts[0] >= 1000) or w.now() >= until - 100:
            screen.close(ref)
            rec["close"] = w.now()
    elif label == "blank":
        times = max(
            (t for key, t in rec["frames"] if key == "expected"), key=len, default=[]
        )
        ack = host.request("seen", handle=handle, times=times)
        rec["done"] = w.now()
        rec["ack"] = ack["status"]
        if ack["status"] == "confirmed":
            need(host.request("receipt", event=handle["event"]) == ack)
            rec["proof"] = [
                ack[k] for k in ("revision", "first", "last", "count", "gap")
            ]


def decide(screen, host, rec, pending, active, until):
    ticket, future = pending.pop(screen)
    g = rec["guest"] = future.result()
    code, unit, fee, total = g["cart"]
    need(code == 201 and unit + fee == total)
    cart = {
        "scope": KEY,
        "revision": ticket["revision"],
        "ticket": ticket["ticket"],
        "checked": g["finish"],
        "unit": unit,
        "fee": fee,
        "available": True,
        "until": until,
    }
    rec["quote"] = host.request("quote", cart=cart)["status"]
    rec["quoted"] = w.now()
    if rec["quote"] == "ready":
        claim = host.request("claim", ttl=3000)
        rec["claim"] = claim["status"]
        if rec["claim"] == "claimed":
            need(host.request("check", handle=claim) == {"status": "live"})
            msg = rec["card"] = claim["message"]
            rec["send"] = w.now()
            ref = r.display.notify(
                screen.notify, msg["revision"], msg["total"], msg["sku"]
            )
            active[screen] = claim, ref


def trial(ask, screens, home, exe, server, seq, head, scene, delay, modes, times):
    c = {
        "scene": scene,
        "head": head,
        "templates": r.calibrate(screens, head + 4),
        "steps": [],
        "lanes": [],
        "pages": {},
    }

    def edit(state):
        at = (
            ask("capture", op="refresh")["at"]
            if state == "refresh"
            else lab.f.edit(ask, state)[0]
        )
        scope, rows = w.parse(lab.f.read(ask)[ZONE])
        need(scope == KEY and rows[-1][0] == head + len(c["steps"]) + 1)
        c["steps"].append([at, rows[-1]])
        return rows[head:]

    a, b, d, _ = lab.plan.path(scene)
    first = edit(a)
    with ExitStack() as stack:
        pool = stack.enter_context(ThreadPoolExecutor(max_workers=len(screens)))
        lanes = []
        for i, s in enumerate(screens):
            path = home / f"{seq}-{i}.db"
            w.start(path, app.r.csv(KEY, first), 100000, True)
            h = stack.enter_context(r.Receiver(exe, path))
            need(h.request("read") == w.EMPTY)
            x = {"mode": modes[(seq + i) % len(screens)], "frames": [], "reads": []}
            c["lanes"].append(x)
            lanes.append((s, h, x))
        edit(b)
        old = edit(d)
        if delay is not None:
            new = edit("refresh")[-1]
        if scene == "silent":
            c["miss"] = ask("capture", op="miss", state=lab.plan.lab.B)["at"]
        file = home / f"{seq}.csv"
        cut = c["cut"] = w.now() + 940
        until = cut + ENDS.get(scene, 5000)
        old[-1][-1] = cut
        if delay is not None:
            new[-1] = until
        publisher.publish(file, KEY, old[-1])
        for s, h, x in lanes:
            kind = x["mode"] if x["mode"] not in times else "marked"
            docs = app.page(KEY, old, kind)
            need(c["pages"].setdefault(kind, docs[0]) == docs[0])
            x["defer"] = w.now()
            need(
                h.request("defer", docs=docs)
                == {"status": "wait", "at": cut, "until": cut + 5000}
            )
            need(h.request("read") == w.EMPTY)
            if scene == "revoked":
                need(h.request("revoke")["status"] == "revoked")
            x["crash"] = h.crash()
        for s, h, x in lanes:
            stack.enter_context(h)
        sources = {}
        for s, h, x in lanes:
            x["boot"] = h.request("due")["status"]
            x["restart"] = w.now()
            if x["mode"] not in times and scene != "revoked":
                sources[s] = stack.enter_context(publisher.client.Source(server, file))
            need(r.mark(x, s) == "blank")
        c["start"] = w.now()
        need(c["start"] < cut)
        active, pending = {}, {}
        lab.sleep(cut)
        while w.now() < cut + 5000:
            if delay is not None and "published" not in c and w.now() >= cut + delay:
                publisher.publish(file, KEY, new)
                c["published"] = w.now()
            for s, h, x in lanes:
                mode = x["mode"]
                n = len(x["reads"])
                if (
                    scene != "revoked"
                    and "decision" not in x
                    and (
                        (s in sources and (n == 0 or (n == 1 and sources[s].changed())))
                        or (mode in times and n < 2 and w.now() >= cut + times[mode][n])
                    )
                ):
                    begin = w.now()
                    if s in sources:
                        payload = sources[s].read()
                        need(payload["scope"] == KEY)
                        row = payload["price"]
                    else:
                        scope, rows, _ = publisher.client.seller.load(file)
                        need(scope == KEY and len(rows) == 1)
                        row = rows[-1]
                    need(row == old[-1] or ("published" in c and row == new))
                    x["reads"].append([begin, row[0], w.now()])
                    if row[0] > head + 3:
                        page = app.page(KEY, [row], "html")
                        need(c["pages"].setdefault("fresh", page[0]) == page[0])
                        reply = h.request("refresh", docs=page)
                        x["decision"] = reply["status"]
                        x["decided"] = w.now()
                        if reply["status"] == "ask":
                            pending[s] = (
                                reply,
                                pool.submit(ask, "clerk", op="guest", zip=ZONE),
                            )
                if s in pending and pending[s][1].done():
                    decide(s, h, x, pending, active, until)
                observe(s, h, x, active, until)
            time.sleep(0.011)
        c["stop"] = w.now()
        need(not pending)
        for s, h, x in lanes:
            need(r.mark(x, s) == "blank")
            x["queue"] = lab.prior.queue(s)
            x["after"] = h.request("read")["status"]
            if s in sources:
                x["mcp"] = [sources[s].reads, sources[s].notifications]
            if x.get("ack") == "confirmed":
                x["duplicate"] = h.request(
                    "refresh", docs=app.page(KEY, [new], "html")
                )["status"]
        c["truth"] = ask("clerk", op="guest", zip=ZONE)
        c["final"] = lab.f.read(ask)[ZONE]
        print(
            scene,
            [(x["mode"], x.get("ack", x.get("decision", "-"))) for x in c["lanes"]],
            flush=True,
        )
        return c


def run(rep, shifted):
    modes = (*SHIFTED, "marked") if shifted else (*FIXED, "html", "text", "marked")
    times = SHIFTED if shifted else FIXED
    scenes = {**SCENES, "brief": 70, "gap": 1470} if shifted else SCENES
    r.display.private()
    need(rep in (0, 1))
    os.umask(0o077)
    with ExitStack() as stack:
        home = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        exe = home / receiver.APP.name
        exe.write_bytes(receiver.package())
        server = home / seller.APP.name
        server.write_bytes(seller.package())
        ask = stack.enter_context(r.store())
        d = {
            "rep": rep,
            "app": hashlib.sha256(exe.read_bytes()).hexdigest(),
            "server": hashlib.sha256(server.read_bytes()).hexdigest(),
            "versions": ask("versions"),
            "initial": ask("clerk", op="setup"),
            "cases": [],
        }
        screens = [stack.enter_context(r.nd.desktop()) for _ in modes]
        for s in screens:
            s.pause(False)
            ref = r.display.notify(s.notify, 1, 99000, "TEST")
            time.sleep(0.15)
            s.close(ref)
        time.sleep(0.2)
        head = 0
        for i, scene in enumerate(tuple(scenes)[:: (-1 if rep else 1)]):
            c = trial(
                ask,
                screens,
                home,
                exe,
                server,
                i + rep * 3,
                head,
                scene,
                scenes[scene],
                modes,
                times,
            )
            d["cases"].append(c)
            (r.OUT / (scene + ".json")).write_text(json.dumps(c))
            head += len(c["steps"])
        d["end"] = ask("clerk", op="close")
        (r.OUT / "trial.json").write_text(json.dumps(d))
        print("OK", flush=True)


if __name__ == "__main__":
    need(sys.argv[2:] in ([], ["shift"]))
    run(int(sys.argv[1]), len(sys.argv) == 3)
