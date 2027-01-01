"""Read a seller publication while a real synthetic card is queued and visible."""

import hashlib
import json
import os
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path

from tools import offerwatch_renew_sentry as agent

from . import catch_renew_fanout_live as f

r, w, lab, need = f.runner, f.w, f.lab, f.need
MODES = ("once", "cart", "site", "zone", "read", "mixed")
SCENES = (
    "steady",
    "fee",
    "edge",
    "unit",
    "lost",
    "silent",
    "held",
    "restored",
    "visible",
    "dropped",
    "slow",
    "final",
)
ZONES = lab.ZONES


def queue(s):
    info = s.properties.GetAll(r.nd.COMMANDS, timeout=2)
    return [int(info[k]) for k in ("paused", "displayedLength", "waitingLength")]


def latest(folder):
    """Read only atomically committed local lab history. Do not invoke WordPress."""

    def available():
        return not any((folder / k).exists() for k in ("pending", "stop"))

    def version():
        s = (folder / "history").stat()
        return s.st_ino, s.st_size, s.st_mtime_ns

    if not available():
        return None
    before = version()
    body = (folder / "history").read_bytes()
    if not available() or before != version():
        return None
    rows = json.loads(body)
    x = rows[-1]
    return [len(rows), x["t"], x["unit"], x["fees"], bool(x["available"]), x["until"]]


def packet(row, z):
    rev, t, unit, fees, ok, end = row
    return agent.public(
        ["PocketLab", "CL-101", z], [rev, t, unit, fees[ZONES.index(z)], ok, end]
    )


def trial(index, ask, screens, exe, home, head):
    scene = SCENES[index]
    rev = head + 3
    folder = ask.lab / "capture"
    d = {
        "scene": scene,
        "head": head,
        "templates": r.calibrate(screens, rev),
        "edits": [],
        "notices": [],
        "reads": [],
        "lanes": [],
        "spots": [],
    }
    with ExitStack() as stack:
        pool = stack.enter_context(ThreadPoolExecutor(max_workers=3))

        def edit(state):
            before = w.now()
            if scene == "silent" and state == lab.B:
                item = ask("capture", op="miss", state=state)
                result = [item["at"], item["counts"]]
            else:
                result = f.edit(ask, state)
            return [before, *result, w.now()]

        d["edits"].append(edit(lab.A))
        initial = f.read(ask)
        clients = []
        for i in range(12):
            zone = ZONES[i % 2]
            fp = home / f"{index}-{i}.db"
            w.start(fp, initial[zone], lab.CAP, True)
            h = stack.enter_context(r.Receiver(exe, fp))
            need(h.request("read") == w.EMPTY)
            clients.append(h)
        for state in [lab.H, lab.D]:
            d["edits"].append(edit(state))
        csv = f.read(ask)
        pending = []
        for i, h in enumerate(clients):
            z = ZONES[i % 2]
            key, rows = w.parse(csv[z])
            need(rows[-1][0] == rev)
            req = h.request("visit", docs=[{"format": "csv", "body": csv[z]}])
            pending.append((key, rows[-1], req))
        d["first"] = latest(folder)
        need(d["first"][0] == rev)
        d["start"] = w.now()
        d["initial"] = {}

        def reader(key):
            g = f.price(ask, key)
            d["initial"][key[2]] = g
            return (*g["cart"][1:], g["finish"])

        replies = f.fan.issue(pending, reader, public=True)
        lanes = []
        for i, (h, q) in enumerate(zip(clients, replies, strict=True)):
            key, row, _ = pending[i]
            need(h.request("quote", cart=q)["total"] == 100000)
            handle = h.request("claim", ttl=7000)
            need(
                handle["status"] == "claimed"
                and h.request("check", handle=handle)["status"] == "live"
            )
            s = screens[(i + index) % 12]
            s.pause(True)
            x = {
                "zone": key[2],
                "mode": MODES[(i // 2 + index) % 6],
                "frames": [],
                "card": handle["message"],
                "send": w.now(),
            }
            ref = r.display.notify(s.notify, rev, 100000, "CL-101")
            x["queued"] = queue(s)
            need(x["queued"] == [1, 0, 1])
            d["lanes"].append(x)
            lanes.append((s, h, x, handle, ref, agent.Sentry(key, row, w.now())))
        d["ready"] = w.now()

        def close(lane):
            s, h, x, handle, ref, gate = lane
            if "close" in x:
                return
            x["close"] = w.now()
            s.close(ref)
            x["closed"] = w.now()
            if gate.stopped:
                x["stopped"] = gate.stopped
                need(agent.discard(h.ledger, handle))
                need(h.request("check", handle=handle)["status"] == "stale")

        def read(reason):
            t = w.now()
            row = latest(folder)
            d["reads"].append([t, w.now(), reason, row])
            for lane in lanes:
                _, _, x, _, _, g = lane
                if (
                    x["mode"] in ("read", "mixed")
                    and "close" not in x
                    and not g.change(
                        packet(row, x["zone"]) if row else None, w.now(), latest=True
                    )
                ):
                    close(lane)

        def deliver(item):
            item["delivered"] = w.now()
            for lane in lanes:
                _, _, x, _, _, g = lane
                if (
                    x["mode"] in ("site", "zone")
                    and "close" not in x
                    and not g.change(
                        packet(item["row"], x["zone"]),
                        w.now(),
                        all_regions=x["mode"] == "site",
                    )
                ):
                    close(lane)
            read("signal")

        waiting = []
        last = rev
        scans = 0

        def watch():
            nonlocal last, scans
            scans += 1
            row = latest(folder)
            at = w.now()
            if row and row[0] > last:
                need(row[0] == last + 1)
                last = row[0]
                item = {"row": row, "observed": at}
                d["notices"].append(item)
                if scene not in ("lost", "dropped"):
                    waiting.append((at + (400 if scene == "slow" else 0), item))
            while (
                waiting
                and waiting[0][0] <= at
                and (scene != "restored" or last == rev + 2)
            ):
                deliver(waiting.pop(0)[1])

        def frame():
            watch()
            for s, h, x, _, _, _ in lanes:
                r.mark(x, s)

        def mutate(state):
            d["edits"].append(edit(state))
            frame()

        def launch():
            spot = {"begin": w.now(), "checks": {}}
            d["spots"].append(spot)
            read("scheduled")
            return {z: pool.submit(ask, "clerk", op="guest", zip=z) for z in ZONES}

        def collect(jobs):
            for z in list(jobs):
                if not jobs[z].done():
                    continue
                g = jobs.pop(z).result()
                d["spots"][-1]["checks"][z] = [w.now(), g]
                for lane in lanes:
                    _, _, x, _, _, guard = lane
                    if (
                        x["zone"] == z
                        and x["mode"] in ("cart", "mixed")
                        and "close" not in x
                        and not guard.cart(g["cart"], w.now())
                    ):
                        close(lane)

        frame()
        for state in {
            "fee": [lab.B],
            "unit": [lab.H],
            "lost": [lab.B],
            "silent": [lab.B],
            "held": [[96000, 4000, 4000, 1]],
            "restored": [lab.B, lab.D],
        }.get(scene, []):
            mutate(state)
        checks = launch()
        while checks:
            collect(checks)
            frame()
            time.sleep(0.009)
        if scene == "edge":
            mutate(lab.C)
        frame()
        for s, _, x, _, _, _ in lanes:
            x["paused"] = queue(s)
        t = d["open"] = w.now()
        for s, _, x, _, _, _ in lanes:
            s.pause(False)
            x["opened"] = w.now()

        future = None
        during = scene in ("visible", "dropped", "slow", "final")
        while w.now() - t < 1550:
            delta = w.now() - t
            if (
                during
                and future is None
                and delta >= (900 if scene == "final" else 100)
            ):
                future = pool.submit(edit, lab.B)
            if len(d["spots"]) == 1 and delta >= 600:
                checks = launch()
            frame()
            collect(checks)
            time.sleep(0.007)
        if future:
            d["edits"].append(future.result())
        while checks:
            collect(checks)
            frame()
        frame()
        need(not waiting)
        for lane in lanes:
            close(lane)
        time.sleep(0.065)
        frame()
        d["scans"] = scans
        for s, h, x, handle, _, _ in lanes:
            spans = [v for name, v in x["frames"] if name == "expected"]
            old = h.request(
                "seen", handle=handle, times=max(spans, key=len, default=[])
            )
            x["ack"] = old["status"]
            if x["ack"] == "confirmed":
                need(h.request("receipt", event=handle["event"]) == old)
                x["evidence"] = [
                    old[n] for n in ("first", "last", "count", "gap", "revision")
                ]
            x["end"] = w.now()
            x["empty"] = queue(s)
            x["after"] = h.request("read")["status"]
            need(x["after"] == "empty" and x["empty"] == [0, 0, 0])
        d["end"] = w.now()
        d["truth"] = {z: ask("clerk", op="guest", zip=z) for z in ZONES}
        d["latest"] = f.read(ask)
        print(
            scene,
            d["open"] - d["ready"],
            d["end"] - d["start"],
            [(x["mode"], x["zone"]) for x in d["lanes"] if x.get("stopped")],
            flush=True,
        )
    return d


def run(part):
    r.display.private()
    need(part in range(3))
    os.umask(0o077)
    with ExitStack() as exits:
        home = Path(exits.enter_context(tempfile.TemporaryDirectory()))
        exe = home / "OfferWatch-Runner.pyz"
        exe.write_bytes(lab.package())
        ask = exits.enter_context(r.store())
        d = {
            "part": part,
            "versions": ask("versions"),
            "app": hashlib.sha256(exe.read_bytes()).hexdigest(),
            "initial": ask("clerk", op="setup"),
            "cases": [],
        }
        screens = [exits.enter_context(r.nd.desktop()) for _ in range(12)]
        for i in range(0, 12, 4):
            subset = screens[i : i + 4]
            for s in subset:
                s.pause(False)
            refs = [r.display.notify(s.notify, 1, 99000, "TEST") for s in subset]
            time.sleep(0.35)
            for s, ref in zip(subset, refs, strict=True):
                s.close(ref)
        time.sleep(0.15)
        head = 0
        for index in range(part * 4, part * 4 + 4):
            d0 = trial(index, ask, screens, exe, home, head)
            (r.OUT / (SCENES[index] + ".json")).write_text(json.dumps(d0))
            head += len(d0["notices"]) + 3
            d["cases"].append(d0)
        d["end"] = ask("clerk", op="close")
        (r.OUT / "trial.json").write_text(json.dumps(d))
        print("OK", flush=True)


if __name__ == "__main__":
    run(int(sys.argv[1]))
