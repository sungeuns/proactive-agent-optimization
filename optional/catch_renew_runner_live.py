"""Offline end-to-end seller changes, fresh cart, receiver processes and Xvfb."""

import hashlib
import json
import os
import sys
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path

from tools.offerwatch_renew_runner_host import Receiver

from . import catch_renew_runner_cases as lab
from . import catch_renew_show_live as display
from . import native_display as nd
from .catch_renew_capture_live import store

a = lab.agent
w, need = a.w, a.need
OUT = Path("/out")


def calibrate(screens, revision):
    # All reference cards are rendered by each independent server before enrollment.
    def stable(allowed):
        until = nd.ms() + 1800
        last = None
        while nd.ms() < until:
            values = [s.snapshot() for s in screens]
            if values != last:
                last = values
                since = nd.ms()
            if nd.ms() - since >= 65 and allowed(values):
                return values
            time.sleep(0.01)
        print(
            "frames",
            [s.templates.get(t, t[:8]) for s, t in zip(screens, last, strict=True)],
            flush=True,
        )
        raise RuntimeError("Display calibration did not stabilize")

    blanks = stable(lambda _: True)
    for s, blank in zip(screens, blanks, strict=True):
        s.templates = {blank: "blank"}
    for name, rev, total, sku in [
        ("expected", revision, 100000, "CL-101"),
        ("wrong", revision, 100001, "CL-101"),
        ("item", revision, 100000, "CL-102"),
        ("old", revision - 1, 100000, "CL-101"),
        ("expected", revision, 100000, "CL-101"),
    ]:
        refs = [display.notify(s.notify, rev, total, sku) for s in screens]
        keys = stable(
            lambda values: all(
                key != blank for key, blank in zip(values, blanks, strict=True)
            )
        )
        for s, key in zip(screens, keys, strict=True):
            need(s.templates.get(key, name) == name)
            s.templates[key] = name
        for s, ref in zip(screens, refs, strict=True):
            s.close(ref)
        stable(lambda values: values == blanks)
    need(all(len(s.templates) == 5 for s in screens))
    return [s.templates for s in screens]


def change(ask, state):
    edit = ask("clerk", op="change", state=state)
    result = ask("capture", op="read")
    need(result["status"] == "ok")
    last = result["records"][-1]
    need([last["unit"], *last["fees"], int(not last["available"])] == state)
    carts = [ask("clerk", op="guest", zip=z) for z in lab.ZONES]
    return {
        "edit": edit,
        "carts": carts,
        "capture": last,
        "revision": len(result["records"]),
    }, result["csv"]


def mark(x, s):
    label = s.state()
    at = w.now()
    if label == "unknown":
        value = s.state()
        if value != "unknown" and w.now() - at <= 4:
            label = value
            at = w.now()
    spans = x["frames"]
    if not spans or label != spans[-1][0]:
        spans.append([label, [at]])
    elif at > spans[-1][1][-1]:
        spans[-1][1].append(at)
    return label


def show_all(lanes, end):
    refs = {}
    for s, host, r, handle in lanes:
        need(mark(r, s) == "blank")
        if handle:
            need(host.request("check", handle=handle) == {"status": "live"})
            m = handle["message"]
            r["send"] = w.now()
            refs[s] = display.notify(s.notify, m["revision"], m["total"], m["sku"])
    until = min(end - 450, w.now() + 1290)
    while w.now() < until:
        for s, _, r, _ in lanes:
            mark(r, s)
        time.sleep(0.01)
    for s, _, r, _ in lanes:
        if s in refs:
            s.close(refs[s])
            r["close"] = w.now()
    time.sleep(0.05)
    for s, host, r, handle in lanes:
        need(mark(r, s) == "blank")
        if handle:
            spans = [v for name, v in r["frames"] if name == "expected"]
            points = max(spans, key=lambda v: v[-1] - v[0], default=[])
            ack = host.request("seen", handle=handle, times=points)
            r["done"] = w.now()
            r["ack"] = ack["status"]
            if ack["status"] == "confirmed":
                need(host.request("receipt", event=handle["event"]) == ack)
                r["evidence"] = [
                    ack[x] for x in ("first", "last", "count", "gap", "revision")
                ]
        r["after"] = host.request("read")["status"]


def trial(ask, screens, index, home, exe):
    name, states = lab.CASES[index]
    offset = 4 * (index % 3) + (1 if index >= 10 else 0)
    with ExitStack() as exits:
        trial = {
            "index": index,
            "templates": calibrate(screens, offset + 4),
            "steps": [],
            "lanes": [],
        }
        steps = trial["steps"]

        def step(i):
            x, src = change(ask, states[i])
            need(x["revision"] == offset + i + 1)
            steps.append(x)
            return src

        src = step(0)
        clients = []
        for n in range(16):
            g, m = divmod((n + 3 * index) % 16, 8)
            zone, mode = lab.ZONES[g], lab.MODES[m]
            key, rows = w.parse(src[zone])
            first = home / f"{index}-{n}.csv"
            first.write_text(a.csv(key, rows[-1:]))
            host = Receiver(exe, first.with_suffix(".db"))
            need(
                host.register(first, lab.CAP, consent=True)
                == {"status": "watching", "revision": offset + 1}
            )
            screen = screens[(n + index) % 16]
            exits.enter_context(host)
            need(host.request("read") == w.EMPTY)
            lane = {
                "zone": zone,
                "mode": mode,
                "screen": (n + index) % 16,
                "frames": [],
                "kills": [],
            }
            if index % 3 == 1:
                lane["kills"].append(host.crash())
            clients.append((screen, host, lane, key))
            trial["lanes"].append(lane)
        cache = {}
        for i in (1, 2):
            src = step(i)
            for zone in lab.ZONES:
                key, rows = w.parse(src[zone])
                r = rows[-1]
                cache[zone, i] = a.p.article(key, r, "html", [])
        if index % 3 == 1:
            for _, host, _, _ in clients:
                exits.enter_context(host)
        src = step(3)
        trial["latest"] = {}
        for zone in lab.ZONES:
            key, all_rows = w.parse(src[zone])
            trial["latest"][zone] = a.csv(key, all_rows[-4:])
        end = steps[-1]["capture"]["t"] + lab.WINDOW
        pending = []
        for screen, host, r, key in clients:
            zone, mode = key[2], r["mode"]
            docs = a.document(key, w.parse(trial["latest"][zone])[1], mode)
            for doc in docs[:-1]:
                need(doc["body"] == cache[zone, doc["revision"] - offset - 1])
            if name == "revoked":
                need(host.request("revoke")["status"] == "revoked")
            r.update(
                bytes=sum(len(d["body"].encode()) for d in docs),
                visits=len(docs),
                received=w.now(),
            )
            req = host.request("visit", docs=docs)
            r["result"] = req["status"]
            if index % 3 == 2:
                r["kills"].append(host.crash())
                exits.enter_context(host)
                other = host.request("visit", docs=docs)
                need(req == other)
                r["repeat"] = other["status"]
            pending.append((screen, host, r, key, req))
        if len(states) > 4:
            step(4)
        offers = []
        for screen, host, r, key, req in pending:
            if req["status"] == "ask":
                cart = ask("clerk", op="guest", zip=key[2])
                r["fresh"] = cart
                status, u, f, total = cart["cart"]
                need(status == 201 and u + f == total)
                q = {
                    "ticket": req["ticket"],
                    "revision": req["revision"],
                    "scope": key,
                    "checked": cart["finish"],
                    "unit": u,
                    "fee": f,
                    "available": True,
                    "until": steps[3]["capture"]["until"],
                }
                r["quote"] = host.request("quote", cart=q)["status"]
            offers.append((screen, host, r))
        lanes = []
        for screen, host, r in offers:
            handle = host.request("claim", ttl=6500)
            r["claim"] = handle["status"]
            if handle["status"] == "claimed":
                r["card"] = handle["message"]
                need(host.request("claim", ttl=6500) == {"status": "busy"})
            else:
                handle = None
            lanes.append((screen, host, r, handle))
        show_all(lanes, end)
        trial["end"] = w.now()
        print(
            index,
            name,
            trial["end"] - end + lab.WINDOW,
            [q.get("ack", q["result"]) for q in trial["lanes"]],
            flush=True,
        )
        return trial


def run(shard):
    display.private()
    need(shard in range(4))
    os.umask(0o077)
    with ExitStack() as exits:
        home = Path(exits.enter_context(tempfile.TemporaryDirectory()))
        exe = home / "OfferWatch-Runner.pyz"
        exe.write_bytes(lab.package())
        ask = exits.enter_context(store())
        data = {
            "shard": shard,
            "versions": ask("versions"),
            "app": hashlib.sha256(exe.read_bytes()).hexdigest(),
            "initial": ask("clerk", op="setup"),
            "cases": [],
        }
        screens = [exits.enter_context(nd.desktop()) for _ in range(16)]
        # Prime the private display services in batches before any measurement.
        for i in range(0, 16, 4):
            subset = screens[i : i + 4]
            for s in subset:
                s.pause(False)
            refs = [display.notify(s.notify, 1, 99000, "TEST") for s in subset]
            time.sleep(0.35)
            for s, ref in zip(subset, refs, strict=True):
                s.close(ref)
        time.sleep(0.15)
        for j in range(shard * 3, shard * 3 + 3):
            row = trial(ask, screens, j, home, exe)
            (OUT / f"{j}.json").write_text(json.dumps(row))
            data["cases"].append(row)
        data["end"] = ask("clerk", op="close")
        (OUT / "trial.json").write_text(json.dumps(data))
        print("OK", flush=True)


if __name__ == "__main__":
    run(int(sys.argv[1]))
