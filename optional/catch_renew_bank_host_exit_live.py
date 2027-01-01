"""Observe a programmed host exit with and without local deadline enforcement."""

import hashlib
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import native_display as nd
from live import TMP, save, tick, update


def lines(name):
    return [
        json.loads(row) for row in (TMP / (name + ".jsonl")).read_text().splitlines()
    ]


def guard():
    # The checkout response and notification ID are handed to this separate process.
    now = tick()
    note = lines("host")[-1]
    raw = (TMP / "checkout.json").read_bytes()
    bill = json.loads(raw)
    nd.must(
        note["status"] == "sent"
        and note["day"] == bill["round"] - 1
        and note["cart"] == hashlib.sha256(raw).hexdigest(),
        "handoff",
    )
    due = bill["until"] - 200
    nd.must(0 < due - now <= 1600, "time")
    time.sleep((due - now) / 1000)
    call = tick()
    subprocess.run(
        [nd.binary("dunstify"), "-C", str(note["notified"])], check=True, timeout=1
    )
    print(
        json.dumps(
            {
                "pid": os.getpid(),
                "id": note["notified"],
                "accepted": now,
                "call": call,
                "done": tick(),
            }
        )
    )


def run(screen, html, pause, assist):
    for key in ("seller", "cashier", "host"):
        (TMP / (key + ".jsonl")).write_text("")
    save("watch", {"active": True, "monitor": True, "max": 2, "limit": 100000})
    snaps = [update(0, None, "bank", html)]
    row = {
        "kind": "bank",
        "html": html,
        "pause": pause,
        "assist": assist,
        "snapshots": snaps,
    }
    env = dict(
        os.environ, DBUS_SESSION_BUS_ADDRESS=screen.env["DBUS_SESSION_BUS_ADDRESS"]
    )
    side = None
    with subprocess.Popen(
        ["/lab/node", "/lab/worker.cjs", "host"],
        env=env,
        text=True,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    ) as proc:
        try:
            row["runtime"] = json.loads(proc.stdout.readline())
            for day, span in [(1, 160), (7, 160), (8, 2060), (10, 2400)]:
                if day == 10 and pause:
                    screen.pause(True)
                d = update(day, snaps[0]["at"], "bank", html)
                start = d["at"]
                d["frames"] = []
                snaps.append(d)
                for target in range(0, span + 1, 20):
                    delay = start + target - tick()
                    if delay > 0:
                        time.sleep(delay / 1000)
                    if day == 10:
                        if target == 160 and assist:
                            side = subprocess.Popen(
                                ["/usr/bin/python3", "-B", __file__, "guard"],
                                env=env,
                                stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE,
                                text=True,
                            )
                        if target == 400:
                            nd.must(proc.poll() is None, "early exit")
                            row["endRequest"] = tick()
                            proc.stdin.write("end\n")
                            proc.stdin.flush()
                        if (
                            target >= 400
                            and "ended" not in row
                            and proc.poll() is not None
                        ):
                            row["ended"] = tick()
                        if target == 1960 and pause:
                            screen.pause(False)
                            row["unpaused"] = tick()
                    d["frames"].append([tick() - start, screen.state()])
            nd.must(proc.wait(timeout=1) == 0, "host exit")
            if side:
                reply = side.communicate(timeout=1)[0]
                nd.must(side.returncode == 0, "removal exit")
                row["helper"] = json.loads(reply)
        finally:
            if proc.poll() is None:
                proc.kill()
            if side and side.poll() is None:
                side.kill()
                side.wait(timeout=1)
    for key in ("seller", "cashier", "host"):
        row[key] = lines(key)
    screen.close(row["host"][-1]["notified"])
    nd.must(
        screen.stable() in screen.templates and screen.state() == "blank", "cleanup"
    )
    print(
        html,
        pause,
        assist,
        row["ended"] - start,
        [
            (x["day"], sum(k != "blank" for t, k in x["frames"]), x["frames"][-1])
            for x in snaps[-2:]
        ],
        file=sys.stderr,
        flush=True,
    )
    return row


def main():
    nd.must(
        Path.cwd() == Path("/tmp/workspace")
        and not Path("/home").exists()
        and socket.if_nameindex() == [(1, "lo")],
        "not a test lab",
    )
    if sys.argv[1] == "guard":
        nd.must(
            os.environ["DBUS_SESSION_BUS_ADDRESS"].startswith(
                "unix:path=/tmp/offer-screen-"
            ),
            "wrong bus",
        )
        guard()
        return
    nd.must(
        not (
            {"DISPLAY", "DBUS_SESSION_BUS_ADDRESS", "WAYLAND_DISPLAY"}
            & os.environ.keys()
        ),
        "display",
    )
    os.umask(0o077)
    with nd.desktop() as screen:
        screen.templates = {screen.stable(): "blank"}
        for n in (100000, 100001, 99000, 99001, 100000):
            k = str(n)
            nd.PANEL[k] = ("OfferWatch   /   Mug", f"배송비 포함 {n:,}원")
            handle = screen.send(k)
            val = screen.stable(next(iter(screen.templates)))
            nd.must(screen.templates.get(val, k) == k, "template")
            screen.templates[val] = k
            screen.close(handle)
            screen.stable(val)
        cases = [
            (h, p, a)
            for h in (True, False)
            for p in (False, True)
            for a in ((False, True) if h else (True, False))
        ]
        out = {"keys": screen.templates, "runs": [run(screen, *c) for c in cases]}
        print(json.dumps(out, separators=(",", ":")))


if __name__ == "__main__":
    main()
