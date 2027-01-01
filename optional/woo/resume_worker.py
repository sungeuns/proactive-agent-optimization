"""One disposable process, operating only on local synthetic files."""

import importlib.util
import json
import os
import sys
from pathlib import Path


def emit(**data):
    print(json.dumps(data), flush=True)


def main(script, folder, method, fault):
    spec = importlib.util.spec_from_file_location("receiver", script)
    w = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(w)
    root = Path(folder)
    receipt = w.receive(root, False)
    emit(receive=receipt["status"], inserted=receipt.get("inserted", False))
    if receipt["status"] not in ("accepted", "repeat"):
        return
    if fault in ("stored", "higher", "stop", "expire"):
        os._exit(71)
    if fault == "sleep":
        emit(gate="defer")
        return
    if method == "once" and not receipt.get("inserted", False):
        emit(gate="skip")
        return
    if method == "claim":
        current = w.run("claim", root)
        if current["status"] != "claimed":
            emit(gate=current["status"])
            return
    elif (root / "done.json").exists():
        emit(gate="submitted")
        return
    else:
        state = w.read(root, "state")
        current = w.entry(root, state)
        if w.tick() >= current["until"]:
            emit(gate="stale")
            return
        if method == "late":
            # The comparison arm has one sequential consumer per directory.
            fresh = w.poll(root, state, w.tick(), w.tick)
            if fresh["status"] != "ready":
                emit(gate=fresh["status"])
                return
            current = dict(fresh, until=min(fresh["until"], current["until"]))
    emit(gate="claimed" if method == "claim" else "prepared")
    if fault == "reserved":
        os._exit(72)
    emit(render=current["total_krw"], until=current["until"])
    w.demand(sys.stdin.readline() == "ok\n")
    if fault == "unknown":
        os._exit(73)
    if method == "claim":
        w.demand(
            w.run("submitted", root, recorded=current["ticket"])
            == w.result("submitted")
        )
    elif method != "once":
        w.write(root, "done", {"submitted": True})
    emit(recorded=method != "once")
    if fault == "done":
        os._exit(74)


if __name__ == "__main__":
    main(*sys.argv[1:])
