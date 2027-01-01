"""Anonymous Store API batches on private virtual desktops."""

import hashlib
import json
import os
import sys
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path

from tools import offerwatch_renew_fanout as fan

from . import catch_renew_runner_live as runner

w, need, lab = runner.w, runner.need, runner.lab
MODES = ("each", "pooled", "each_check", "pooled_check")
CASES = ("one", "two", "before", "after")


def edit(ask, state):
    output = ask("clerk", op="change", state=state)
    return [output["at"], output["counts"]]


def read(ask):
    data = ask("capture", op="read")
    need(data["status"] == "ok")
    return data["csv"]


def price(ask, scope):
    data = ask("clerk", op="guest", zip=scope[2])
    need(data["cart"][0] == 201)
    return data


def trial(index, scene, ask, screens, exe, home, head):
    mode = MODES[index]
    split = scene == "two"
    zones = lab.ZONES[: 2 if split else 1]
    owners = list(zones) * (8 if split else 16)
    rev = head + 3
    row = {
        "scene": scene,
        "templates": runner.calibrate(screens, rev),
        "head": head,
        "edits": [],
        "carts": [],
        "lanes": [],
    }
    with ExitStack() as exits:
        row["edits"].append(edit(ask, lab.A))
        a = read(ask)
        members = []
        for i, zone in enumerate(owners):
            fp = home / f"{scene}-{i}.db"
            w.start(fp, a[zone], lab.CAP, True)
            client = exits.enter_context(runner.Receiver(exe, fp))
            need(client.request("read") == w.EMPTY)
            members.append(client)
        row["edits"].append(edit(ask, lab.H))
        row["edits"].append(edit(ask, lab.D))
        history = read(ask)
        claims = []
        for member, z in zip(members, owners, strict=True):
            scope, rows = w.parse(history[z])
            need(rows[-1][0] == rev)
            req = member.request("visit", docs=[{"format": "csv", "body": history[z]}])
            claims.append((scope, rows[-1], req))
        row["old"] = rows[-1][1]
        row["begin"] = w.now()

        def reader(scope):
            g = price(ask, scope)
            row["carts"].append([scope[2], g])
            return (*g["cart"][1:], g["finish"])

        replies = fan.issue(claims, reader, public=mode.startswith("pooled"))
        row["quoted"] = w.now()
        for member, q in zip(members, replies, strict=True):
            m = member.request("quote", cart=q)
            need(m["total"] == lab.CAP and m["revision"] == rev)
        if scene == "before":
            row["edits"].append(edit(ask, lab.B))
        row["check"] = [w.now()]
        if mode.endswith("_check"):
            latest = read(ask)
            row["check"].extend([w.now(), w.parse(latest["63122"])[1][-1][0]])
            row["states"] = []
            for member, z in zip(members, owners, strict=True):
                answer = member.request(
                    "visit", docs=[{"format": "csv", "body": latest[z]}]
                )
                row["states"].append(answer["status"])
        if scene == "after":
            row["edits"].append(edit(ask, lab.B))
        row["dispatch"] = w.now()
        lanes = []
        for i, (member, z, q) in enumerate(zip(members, owners, replies, strict=True)):
            h = member.request("claim", ttl=5000)
            r = {"frames": [], "zone": z, "checked": q["checked"], "claim": h["status"]}
            if r["claim"] == "claimed":
                r["card"] = h["message"]
            else:
                h = None
            row["lanes"].append(r)
            lanes.append((screens[(i + index) % 16], member, r, h))
        runner.show_all(lanes, row["begin"] + lab.WINDOW)
        row["end"] = w.now()
        row["truth"] = {z: price(ask, ["PocketLab", "CL-101", z]) for z in zones}
        row["latest"] = read(ask)
        print(
            mode,
            scene,
            row["end"] - row["begin"],
            len(row["carts"]),
            sum(x.get("ack") == "confirmed" for x in row["lanes"]),
            flush=True,
        )
        return row


def run(index):
    runner.display.private()
    need(index in range(4))
    os.umask(0o077)
    with ExitStack() as exits:
        home = Path(exits.enter_context(tempfile.TemporaryDirectory()))
        exe = home / "OfferWatch-Runner.pyz"
        exe.write_bytes(lab.package())
        ask = exits.enter_context(runner.store())
        data = {
            "index": index,
            "versions": ask("versions"),
            "app": hashlib.sha256(exe.read_bytes()).hexdigest(),
            "initial": ask("clerk", op="setup"),
            "cases": [],
        }
        screens = [exits.enter_context(runner.nd.desktop()) for _ in range(16)]
        for i in range(0, 16, 4):
            part = screens[i : i + 4]
            for s in part:
                s.pause(False)
            refs = [runner.display.notify(s.notify, 1, 99000, "TEST") for s in part]
            time.sleep(0.35)
            for s, ref in zip(part, refs, strict=True):
                s.close(ref)
        time.sleep(0.15)
        head = 0
        for i in range(4):
            scene = CASES[(index + i) % 4]
            row = trial(index, scene, ask, screens, exe, home, head)
            (runner.OUT / f"{scene}.json").write_text(json.dumps(row))
            data["cases"].append(row)
            head += len(row["edits"])
        data["end"] = ask("clerk", op="close")
        (runner.OUT / "trial.json").write_text(json.dumps(data))
        print("OK", flush=True)


if __name__ == "__main__":
    run(int(sys.argv[1]))
