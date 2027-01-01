"""Observe the real stdin/stdout queue under rolling arrivals with no input EOF."""

import json
import select
import subprocess
import sys
import tempfile
import time
from hashlib import sha256
from pathlib import Path

from tools import offerwatch_renew_firstgrant_queue as service

ROOT = Path(__file__).resolve().parents[1]
db, need = service.db, service.need
ROWS = service.offers.cli.SAMPLE["requests"]
CASES = {"short": (25, 820), "rolling": (45, 820), "long": (25, 2000)}
ARMS = {"now": (0, 0), "edge": (250, 0), "early": (250, 25), "earliest": (250, 100)}


def files():
    paths = [
        Path(m.__file__)
        for m in (service, db, service.core, service.offers.cli, service.offers)
    ]
    paths += [
        Path(__file__),
        ROOT / "research/catch-renew-firstgrant-queue-plan.ko.md",
        ROOT / "examples/renew-firstgrant/requests.json",
    ]
    return {str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest() for p in paths}


def schedule():
    for n in range(4):
        arms = list(ARMS)
        for case in list(CASES)[:: (-1 if n % 2 else 1)]:
            for arm in arms[n:] + arms[:n]:
                yield case, arm


def trial(case, arm, folder):
    path = folder / "merchant.db"
    db.create(path, 5000, 2, 2, db.now() + 30000)
    delay, ttl = CASES[case]
    wait, margin = ARMS[arm]
    args = [
        sys.executable,
        "-B",
        "-S",
        "-m",
        service.__name__,
        "queue",
        "--db",
        str(path),
        "--wait-ms",
        str(wait),
        "--margin-ms",
        str(margin),
    ]
    with subprocess.Popen(
        args, cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0
    ) as child:

        def read():
            need(select.select([child.stdout], [], [], 5)[0])
            raw = child.stdout.readline()
            return [time.time_ns(), json.loads(raw)]

        try:
            child.stdin.write(b"[]\n")
            need(read()[1] == {"line": 1, "action": "hold"})
            start = time.time_ns()
            inputs = []
            replies = []
            for i, r in enumerate(ROWS):
                target = start + i * delay * 1000000
                while True:
                    seconds = (target - time.time_ns()) / 1e9
                    if seconds <= 0:
                        break
                    if select.select([child.stdout], [], [], seconds)[0]:
                        replies.append(read())
                t = time.time_ns()
                until = (t if case == "rolling" else start) // 1000000 + ttl
                req = [f"C{i}", *r, until]
                inputs.append([t, req])
                child.stdin.write(json.dumps(req).encode() + b"\n")
            while len(replies) < 6:
                replies.append(read())
            child.stdin.close()
            need(child.wait(timeout=5) == 0)
        finally:
            if child.poll() is None:
                child.kill()
    return {
        "case": case,
        "arm": arm,
        "start": start,
        "inputs": inputs,
        "replies": replies,
        "ledger": db.transact(path, "report", {})["campaign"],
    }


def run():
    records = []
    pins = files()
    for case, arm in schedule():
        with tempfile.TemporaryDirectory() as folder:
            records.append(trial(case, arm, Path(folder)))
    need(files() == pins)
    return {"sources": pins, "trials": records}


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
