"""Rehearse the three local trials. Use only the synthetic bundled materials."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
AGENT = ROOT / "agent"
SHOP = ROOT / "seller"


def check(condition):
    if not condition:
        raise RuntimeError("Unexpected trial response")


def exercise(base):
    reviews = []
    replay = 0

    def call(user, cmd, step, packet=None):
        nonlocal replay
        epoch = str(1700000000 + step)
        args = [
            sys.executable,
            "-I",
            "-B",
            "-S",
            "watch.py",
            cmd,
            str(base / (user + ".db")),
        ]
        if cmd == "init":
            args.append(user + ".json")
        if cmd != "withdraw":
            args.extend([epoch, epoch])
        data = None if packet is None else (SHOP / (packet + ".json")).read_bytes()
        doc = json.loads(
            subprocess.check_output(args, input=data, cwd=AGENT, timeout=10)
        )
        check(all(doc[k] is False for k in ("sent", "may_display", "scheduled")))
        if doc["status"] == "review":
            reviews.append([user, doc["observed"], doc["over_at"]])
        if doc["status"] == "replay":
            replay += 1
        return doc["status"]

    for user in ("early", "later", "higher", "closed"):
        if user == "early":
            check(call(user, "init", 200, "first") == "started")
            check(call(user, "sync", 300, "second") == "advanced")
            check(call(user, "take", 300) == "review")
        else:
            check(call(user, "init", 300, "second") == "started")
        if user == "closed":
            check(call(user, "withdraw", 300) == "withdrawn")
            check(call(user, "sync", 500, "latest") == "withdrawn")
            continue
        check(call(user, "sync", 500, "latest") == "advanced")
        check(call(user, "sync", 500, "latest") == "replay")
        check(call(user, "take", 500) == ("empty" if user == "higher" else "review"))
        check(call(user, "take", 500) == "empty")
        check(call(user, "sync", 600, "repeated") == "advanced")
        check(call(user, "take", 600) == "empty")
    check(
        reviews
        == [
            ["early", 1700000300, 1700000200],
            ["early", 1700000500, 1700000400],
            ["later", 1700000500, 1700000400],
        ]
    )
    return {"reviews": reviews, "replays": replay, "withdrawn": 1, "sent": False}


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        print(json.dumps(exercise(Path(tmp))))
