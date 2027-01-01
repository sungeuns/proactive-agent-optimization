"""Local independent worker processes use one synthetic seller campaign per trial."""

import json
import os
import signal
import subprocess
import sys
import tempfile
import time
from contextlib import ExitStack
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_firstgrant_cli as cli

db, need = cli.ledger, cli.need
ROOT = Path(__file__).resolve().parents[1]
MODULE = "optional.catch_renew_firstgrant_race_live"
N = 12
ROUNDS = 8


def sources():
    files = [
        Path(__file__),
        Path(cli.__file__),
        Path(db.__file__),
        Path(cli.core.__file__),
        ROOT / "research/catch-renew-firstgrant-plan.ko.md",
    ]
    return {str(f.relative_to(ROOT)): sha256(f.read_bytes()).hexdigest() for f in files}


def batch(name, until):
    return {"entries": [[name, 1, 1, 5000, until]], "policy": "maximum"}


def emit(value):
    print(json.dumps(value), flush=True)


def worker():
    emit("ready")
    for line in sys.stdin:
        path, op, packet, start = json.loads(line)
        if op == "before":
            run = db.perform

            def interrupt(*args, run=run):
                run(*args)
                os.kill(os.getpid(), signal.SIGKILL)

            with patch.object(db, "perform", interrupt):
                db.transact(Path(path), "batch", packet)
        if op == "after":
            db.transact(Path(path), "batch", packet)
            os.kill(os.getpid(), signal.SIGKILL)
        remaining = start - time.monotonic_ns()
        if remaining > 0:
            time.sleep(remaining / 1e9)
        begin = time.monotonic_ns()
        answer = db.transact(Path(path), op, packet)
        end = time.monotonic_ns()
        if op == "batch":
            answer = answer["results"][0]["state"]
        else:
            answer = [answer["grant"]["state"], answer["transition"]]
        emit([begin - start, end - start, answer])


def spawn(stack):
    p = stack.enter_context(
        subprocess.Popen(
            [sys.executable, "-B", "-S", "-m", MODULE, "worker"],
            cwd=ROOT,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        )
    )
    stack.callback(stop, p)
    return p


def stop(p):
    if p.poll() is None:
        p.terminate()


def wave(workers, path, op, requests):
    start = time.monotonic_ns() + 30000000
    for p, body in zip(workers, requests, strict=True):
        p.stdin.write(json.dumps([str(path), op, body, start]) + "\n")
        p.stdin.flush()
    return [json.loads(p.stdout.readline()) for p in workers]


def study():
    data = {"sources": sources(), "rounds": [], "killed": []}
    with tempfile.TemporaryDirectory() as temp, ExitStack() as stack:
        workers = [spawn(stack) for _ in range(N)]
        need(all(json.loads(p.stdout.readline()) == "ready" for p in workers))
        for n in range(ROUNDS):
            for name, funds, quota in (
                ("funds", 5000, N),
                ("units", N * 5000, 1),
                ("both", 15000, 3),
                ("same", N * 5000, N),
            ):
                path = Path(temp) / f"{n}-{name}"
                expiry = db.now() + 60000
                db.create(path, funds, quota, quota, expiry)
                entries = [
                    batch("C0" if name == "same" else "C" + str(i), expiry)
                    for i in range(N)
                ]
                trial = {
                    "mode": name,
                    "round": n,
                    "initial": wave(workers, path, "batch", entries),
                }
                trial["again"] = wave(workers, path, "batch", entries)
                trial["report"] = db.transact(path, "report", {})["campaign"]
                winners = [i for i, v in enumerate(trial["initial"]) if v[2] == "held"]
                need(winners)
                claims = [
                    {"cart": entries[winners[i % len(winners)]]["entries"][0][0]}
                    for i in range(N)
                ]
                for op in ("take", "use"):
                    trial[op] = wave(workers, path, op, claims)
                trial["final"] = db.transact(path, "report", {})["campaign"]
                data["rounds"].append(trial)
        for op in ("before", "after"):
            for n in range(4):
                filename = Path(temp) / (op + str(n))
                expiry = db.now() + 60000
                db.create(filename, 5000, 1, 1, expiry)
                entry = batch("C", expiry)
                p = spawn(stack)
                need(json.loads(p.stdout.readline()) == "ready")
                p.stdin.write(json.dumps([str(filename), op, entry, 0]) + "\n")
                p.stdin.flush()
                code = p.wait(timeout=10)
                data["killed"].append(
                    {
                        "phase": op,
                        "exit": code,
                        "before": db.transact(filename, "report", {})["campaign"],
                        "retry": db.transact(filename, "batch", entry)["campaign"],
                    }
                )
        for p in workers:
            p.stdin.close()
            need(p.wait(timeout=10) == 0)
    need(sources() == data["sources"])
    return data


if __name__ == "__main__":
    if sys.argv[1:] == ["worker"]:
        worker()
    else:
        emit(study())
