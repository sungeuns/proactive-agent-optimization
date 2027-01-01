"""Synthetic crash boundaries. Only disposable isolated child processes exit."""

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from tools import offerwatch_renew_onecheck as gate

clock = gate.agent.clock
KEY = {"sku": "OW-A", "event": "H7"}
SCENES = (
    "normal",
    "insert",
    "owner",
    "giveup",
    "long",
    "slow",
    "resolve",
    "after",
    "revoke",
    "replace",
)


def send(message):
    print(json.dumps(message), flush=True)


def step(db, watch, request, fault=False):
    if fault:
        con = sqlite3.connect(gate.location(db, watch), timeout=1, isolation_level=None)
        gate.initialize(con)
        staged = gate.decide(con, watch, request)
        send([clock(), "uncommitted", staged["state"]])
        os._exit(73)
    return gate.request(db, watch, request)


def worker():
    for line in sys.stdin:
        cmd = json.loads(line)
        first = cmd["first"]
        mode = cmd["mode"]
        root = Path(cmd["root"])
        db = root / "local.db"
        watch = root / "w.json"
        ttl = 3000 if mode == "long" else 600
        result = []
        for attempt in range(2):
            reply = step(
                db,
                watch,
                {**KEY, "op": "claim", "ttl": ttl},
                first and mode == "insert",
            )
            state = reply["state"]
            result.append([clock(), state, reply.get("until")])
            if (
                state != "wait"
                or attempt == 1
                or mode == "giveup"
                or reply["until"] >= cmd["end"]
            ):
                break
            time.sleep(max(0, (reply["until"] + 2 - clock()) / 1000))
        if state == "owner":
            if first and mode in ("owner", "giveup", "long"):
                send(result)
                os._exit(74)
            if first and mode in ("slow", "replace", "revoke"):
                send(result)
                if sys.stdin.readline().strip() != "continue":
                    raise RuntimeError("missing handshake")
                result = []
                if mode == "slow":
                    time.sleep(max(0, (reply["until"] + 250 - clock()) / 1000))
            time.sleep(0.070)
            end = step(
                db,
                watch,
                {**KEY, "op": "resolve", "token": reply["token"], "verdict": "accept"},
                first and mode == "resolve",
            )
            result.append([clock(), end["state"], None])
            if first and mode == "after":
                send(result)
                os._exit(75)
            if end["state"] == "won":
                result.append([clock(), "emit", None])
        send(result)


def spawn():
    return subprocess.Popen(
        [
            sys.executable,
            "-B",
            "-S",
            "-m",
            "optional.catch_renew_onecheck_fault_live",
            "--worker",
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )


def push(child, cmd):
    child.stdin.write(json.dumps(cmd) + "\n")
    child.stdin.flush()


def scene(mode):
    with (
        tempfile.TemporaryDirectory() as folder,
        ThreadPoolExecutor(max_workers=9) as pool,
    ):
        watch = Path(folder) / "w.json"
        kids = [spawn() for _ in range(9)]
        try:

            def prepare(proc):
                # Module startup is explicitly outside the deadline.
                proc.stdin.write("")
                return proc.stdout.readline().strip()

            if list(pool.map(prepare, kids)) != ["ready"] * 9:
                raise ValueError("handshake")
            now = clock()
            doc = gate.agent.example(now)
            watch.write_text(json.dumps(doc))
            args = {"root": folder, "mode": mode, "end": now + 1600}
            first = kids[0]
            push(first, {**args, "first": True})
            a = json.loads(first.stdout.readline())
            if mode in ("insert", "owner", "giveup", "long", "resolve", "after"):
                first.wait(timeout=2)
            if mode in ("replace", "revoke"):
                row = doc["watches"][0]
                if mode == "replace":
                    row["cost"] += 1
                else:
                    row["state"] = "revoked"
                watch.write_text(json.dumps(doc))
            start = clock()
            for p in kids[1:]:
                push(p, {**args, "first": False})
            if mode in ("slow", "replace", "revoke"):
                first.stdin.write("continue\n")
                first.stdin.flush()
                a.extend(json.loads(first.stdout.readline()))
            other = [json.loads(p.stdout.readline()) for p in kids[1:]]
            for p in kids:
                p.stdin.close()
            codes = [p.wait(timeout=3) for p in kids]
            with sqlite3.connect(Path(folder) / "local.db") as con:
                final = con.execute("SELECT phase FROM work").fetchall()
                valid = con.execute("PRAGMA integrity_check").fetchone()
            return {
                "mode": mode,
                "codes": codes,
                "start": now,
                "others": start,
                "primary": a,
                "followers": other,
                "phase": final,
                "check": valid,
            }
        finally:
            for p in kids:
                if p.poll() is None:
                    p.terminate()
                p.wait(timeout=2)
                p.stdin.close()
                p.stdout.close()


if __name__ == "__main__":
    if sys.argv[1:] == ["--worker"]:
        print("ready", flush=True)
        worker()
    else:
        send([scene(m) for m in (*SCENES, *reversed(SCENES))])
