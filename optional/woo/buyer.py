"""Isolated synthetic recipient. Its private pipe carries no seller schedule."""

import json
import sys
import time
from pathlib import Path

from pao.core import Agent
from pao.demo import offer

from .reader import CEILING, MODES, POLLS, SKU, candidate, hint, price_of

# Frozen before the seller selects a schedule. Same cadence in all polling arms.
SECONDS = 38
CADENCE = 5


def now():
    return int(time.time())


def send(op, **fields):
    print(json.dumps({"op": op, **fields}), flush=True)


def rpc(op):
    send(op)
    return json.loads(input())


def setup(folder, amount):
    agent = Agent(folder / "watch.db", now)
    expires = now() + 120
    first = offer(1, total=amount, sku=SKU, until=expires)
    sid = agent.propose(
        first, "private", approved=True, ceiling=CEILING, kind="price", expires=expires
    )
    agent.decide(sid, first, 1, "setup", activate=True)
    (folder / "id").write_text(sid, encoding="ascii")


def resume(folder, mode):
    if mode not in MODES:
        raise ValueError("Unrecognized reader")
    agent = Agent(folder / "watch.db", now)
    sid = (folder / "id").read_text(encoding="ascii")
    w = agent.watch(sid)
    if w["sku"] != SKU or w["state"] != "active" or w["expires"] <= now() + SECONDS:
        raise ValueError("Expired or missing permission")
    origin = rpc("ready")
    revision = w["version"]
    for i in range(1, SECONDS, CADENCE):
        if mode in POLLS:
            time.sleep(max(0, origin + i - time.time()))
            response = rpc("read")
        else:
            response = rpc("wait")
            if response is None:
                break
        if not candidate(hint(mode, response)):
            continue
        # Today's checkout may disagree with a correct item price or stale list.
        began = now()
        amount = price_of(rpc("guest"))
        if amount is None or now() >= began + 3:
            continue
        revision += 1
        current = offer(revision, total=amount, sku=SKU, until=began + 3)
        result = agent.decide(sid, current, revision, str(revision))
        if result == "recorded":
            break
    receipts = Agent(folder / "watch.db", now).receipts()
    if len(receipts) > 1:
        raise RuntimeError("Duplicate commitment")
    send(
        "done",
        receipt=(
            {k: receipts[0][k] for k in ("total", "sku", "received")}
            if receipts
            else None
        ),
    )


if __name__ == "__main__":
    directory = Path(sys.argv[1])
    if sys.argv[2] == "enroll":
        setup(directory, int(sys.argv[3]))
    else:
        resume(directory, sys.argv[2])
