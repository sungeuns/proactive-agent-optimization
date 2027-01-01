"""Wait for a shop edit in a private pipe. The initial plan has no sale clock."""

import json
import os
import runpy
import sys
from pathlib import Path


def listen():
    d = Path(os.environ["HOME"])
    choose = runpy.run_path(str(d / "notice.py"))["choose"]
    owner = runpy.run_path(str(d / "owner.py"))["Owner"](d / "watch.db")
    dispatch = runpy.run_path(str(Path(__file__).with_name("closed_worker.py")))["run"]
    config = json.loads(sys.stdin.readline())
    if {"at", "end", "rev"} & config.keys():
        raise ValueError("unexpected advance schedule")
    print("listening", flush=True)
    for line in sys.stdin:
        msg = json.loads(line)
        if owner.handle("status")["status"] != "armed":
            action = "closed"
        else:
            action = choose(config["mode"], msg["rev"], msg["html"])
        print(action, flush=True)
        if action == "quote":
            dispatch(d, {**config, **{k: msg[k] for k in ("at", "end", "rev")}})


if __name__ == "__main__":
    listen()
