"""Paired real work on one store with a simulated seller commitment."""

import hashlib
import json
import os
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path

from tools import offerwatch_renew_promise as policy

from . import catch_renew_fanout_live as f

r, lab, w, need = f.runner, f.lab, f.w, f.need
SCENES = ("steady", "short", "honored", "missing", "breach", "unchanged")
ZONE = "63122"


def wait_for(t):
    while w.now() < t:
        time.sleep(0.002)


def trial(index, ask, screens, exe, home, head):
    scene = SCENES[index]
    rev = head + 3
    d = {
        "scene": scene,
        "head": head,
        "templates": r.calibrate(screens, rev),
        "edits": [],
        "lanes": [],
    }
    with ExitStack() as stack:

        def edit(state):
            d["edits"].append(f.edit(ask, state))

        edit(lab.A)
        first = f.read(ask)[ZONE]
        clients = []
        for i in range(8):
            fp = home / f"{index}-{i}.db"
            w.start(fp, first, lab.CAP, True)
            h = stack.enter_context(r.Receiver(exe, fp))
            need(h.request("read") == w.EMPTY)
            clients.append(h)
        edit(lab.H)
        edit(lab.D)
        csv = f.read(ask)[ZONE]
        scope, rows = w.parse(csv)
        latest = rows[-1]
        need(latest[0] == rev)

        def visit(h):
            return h.request("visit", docs=[{"format": "csv", "body": csv}])

        requests = [(scope, latest, visit(h)) for h in clients]
        d["begin"] = w.now()

        def reader(key):
            cart = f.price(ask, key)
            d["cart"] = cart
            return (*cart["cart"][1:], cart["finish"])

        quotes = f.fan.issue(requests, reader, public=True)
        for h, q in zip(clients, quotes, strict=True):
            need(h.request("quote", cart=q)["total"] == lab.CAP)
        need(csv == f.read(ask)[ZONE])
        for h in clients:
            need(visit(h)["status"] == "queued")
        issued = d["issued"] = w.now()
        short = scene in ("short", "unchanged")
        through = issued + (250 if short else 2200)
        offer = d["offer"] = (
            None
            if scene == "missing"
            else {
                "scope": scope,
                "revision": rev,
                "unit": latest[2],
                "fee": latest[3],
                "issued": issued,
                "through": through,
            }
        )
        if short:
            wait_for(through)
        if scene in ("short", "breach"):
            edit(lab.B)
            d["independent"] = f.price(ask, scope)
        d["dispatch"] = w.now()
        lanes = []
        for i, h in enumerate(clients):
            guarded = bool((i + index) % 2)
            at = w.now()
            use = not guarded or policy.accepts(scope, latest, offer, at)
            x = {"guarded": guarded, "at": at, "frames": []}
            g = None
            if use:
                g = h.request("claim", ttl=5000)
                need(g["status"] == "claimed")
                x["card"] = g["message"]
            d["lanes"].append(x)
            lanes.append((screens[i], h, x, g))
        r.show_all(lanes, d["begin"] + lab.WINDOW)
        d["end"] = w.now()
        d["post"] = f.price(ask, scope)
        if scene == "honored":
            wait_for(through)
            edit(lab.B)
            d["raised"] = f.price(ask, scope)
        d["latest"] = f.read(ask)[ZONE]
        print(
            scene,
            d["end"] - issued,
            sum(x.get("ack") == "confirmed" for x in d["lanes"]),
            flush=True,
        )
    return d


def run():
    r.display.private()
    os.umask(0o077)
    with ExitStack() as exits:
        home = Path(exits.enter_context(tempfile.TemporaryDirectory()))
        exe = home / "OfferWatch-Runner.pyz"
        exe.write_bytes(lab.package())
        ask = exits.enter_context(r.store())
        d = {
            "versions": ask("versions"),
            "app": hashlib.sha256(exe.read_bytes()).hexdigest(),
            "initial": ask("clerk", op="setup"),
            "cases": [],
        }
        screens = [exits.enter_context(r.nd.desktop()) for _ in range(8)]
        for part in [screens[:4], screens[4:]]:
            for s in part:
                s.pause(False)
            refs = [r.display.notify(s.notify, 1, 99000, "TEST") for s in part]
            time.sleep(0.35)
            for s, ref in zip(part, refs, strict=True):
                s.close(ref)
        time.sleep(0.15)
        head = 0
        for i, scene in enumerate(SCENES):
            row = trial(i, ask, screens, exe, home, head)
            (r.OUT / (scene + ".json")).write_text(json.dumps(row))
            head += len(row["edits"])
            d["cases"].append(row)
        d["end"] = ask("clerk", op="close")
        (r.OUT / "trial.json").write_text(json.dumps(d))
        print("OK", flush=True)


if __name__ == "__main__":
    run()
