"""Compare fixed and cancellable transient notifications in two virtual desktops."""

import json
import os
import socket
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_duewatch_lease as lease

from .catch_renew_floor_live import MS, nd, need, sleep_until
from .catch_renew_wave_live import NS

TRIALS = [
    ("stable", 0),
    ("held", 616),
    ("held", 676),
    ("held", 755),
    ("revoked", 200),
    ("changed", 200),
    ("other", 200),
    ("invalid", 200),
    ("revoked", -100),
]


def one(root, desks, pool, mode, delay):
    doc = lease.agent.example(lease.agent.clock())
    row = doc["watches"][0]
    path = root / "watch"
    path.write_text(json.dumps(doc))
    token = lease.ticket(path, "OW-A")
    need(token)
    start = NS() + 150 * MS

    def replace():
        if mode == "stable":
            return None
        if mode == "held":
            row["hint"]["reviewAt"] = None
        if mode == "revoked":
            row["state"] = "revoked"
        if mode == "changed":
            row["cost"] += 1
        if mode == "other":
            doc["watches"][1]["state"] = "revoked"
        next_path = root / "new"
        next_path.write_text("{" if mode == "invalid" else json.dumps(doc))
        sleep_until(start + delay * MS)
        before = NS()
        next_path.replace(path)
        return [before, NS()]

    def send(i):
        result = {"issue": None, "clear": None}

        def show(ms):
            before = NS()
            key = desks[i].send("exact", ms)
            result["issue"] = [before, NS(), key, ms]
            return key

        def clear(key):
            before = NS()
            desks[i].close(key)
            result["clear"] = [before, NS(), key]

        sleep_until(start)
        if i == 1:
            result["state"] = lease.display(path, token, show, clear, guard=2000)
        elif lease.ticket(path, "OW-A") == token:
            show(760)
            result["state"] = "fixed"
        else:
            result["state"] = "skip"
        return result

    change = pool.submit(replace)
    requests = [pool.submit(send, i) for i in range(2)]
    frames = []
    for j in range(-2, 101):
        sleep_until(start + j * 10 * MS)
        frames.append([[NS(), s.state()] for s in desks])
    return {
        "mode": mode,
        "delay": delay,
        "start": start,
        "change": change.result(),
        "events": [r.result() for r in requests],
        "frames": frames,
    }


def main():
    need(socket.if_nameindex() == [(1, "lo")] and not Path("/home").exists())
    os.umask(0o077)
    old = nd.child

    def prepared(args, env):
        if Path(args[0]).name == "dunst":
            subprocess.run(
                ["/usr/bin/fc-list"],
                env=env,
                stdout=subprocess.DEVNULL,
                timeout=10,
                check=True,
            )
        return old(args, env)

    with ExitStack() as stack, ThreadPoolExecutor(max_workers=3) as pool:
        with patch.object(nd, "child", prepared):
            desks = [stack.enter_context(nd.desktop()) for _ in range(2)]
        nd.PANEL["exact"] = ("OfferWatch   /   OW-A", "배송비 포함 100,000원")
        for s in desks:
            s.calibrate()
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        trials = [one(root, desks, pool, k, d) for k, d in TRIALS]
        print(json.dumps({"templates": [x.templates for x in desks], "trials": trials}))


if __name__ == "__main__":
    main()
