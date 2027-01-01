"""Drop just the writer's reply. This offline example never calls a display API."""

import json
import os
import runpy
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

proof = SimpleNamespace(**runpy.run_path(str(Path(__file__).with_name("witness.py"))))
q = proof.queue
KEY = {"sku": "OW-A", "event": "H7"}


def dropped(db, path, req, mark):
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            "-B",
            "-S",
            str(Path(__file__).resolve()),
            "--demo-child",
            str(db),
            str(path),
        ],
        input=json.dumps([req, mark]).encode(),
        capture_output=True,
        check=False,
        timeout=8,
    )
    q.need(result.returncode == 77 and not result.stdout)
    return False


def play(root, mode):
    db = root / "queue.db"
    file = root / "watch.json"
    now = q.agent.clock()
    doc = q.agent.example(now)
    file.write_text(json.dumps(doc), encoding="utf-8")

    def call(op, **kw):
        return q.request(db, file, {"op": op, **KEY, **kw})

    # First fictional quote is within the customer's delivered-price cap.
    initial = call("claim", ttl=5000, receivedAt=now)
    q.need(initial["state"] == "owner")
    queued = call("resolve", token=initial["token"], verdict="accept")
    q.need(queued == {"state": "queued"})
    # A new host reads the local queue after the checker has exited.
    if mode == "withdraw":
        doc["watches"][0]["state"] = "revoked"
        file.write_text(json.dumps(doc), encoding="utf-8")
    pending = q.request(db, file, {"op": "list"})
    q.need(pending["state"] == "ready")
    if mode == "withdraw":
        q.need(pending["items"] == [])
        print("관심 철회 · 대기 0건")
        return
    q.need(pending["items"] == [KEY])
    task = call("take", ttl=5000)
    q.need(task["state"] == "owner")
    ticket = q.lease.ticket(file, KEY["sku"])
    total = 100001 if mode == "fee" else 99000
    if total > 100000:
        answer = call("finish", token=task["token"], verdict="reject")
        q.need(answer == {"state": "rejected"})
        print("1원 초과 · 표시 안 함")
    else:
        writer = dropped if mode == "lost" else proof.writer
        result = proof.finish(db, file, KEY, task["token"], commit=writer)
        q.need(result == {"state": "won", "writerAnswered": mode != "lost"})
        q.need(ticket and ticket == q.lease._current(file, KEY["sku"]))
        label = "기록 직후 자식 종료" if mode == "lost" else "정상"
        print(f"{label} · 모의 표시 {total:,}원 · 1회")
    q.need(call("take", ttl=5000) == {"state": "done"})
    q.need(q.request(db, file, {"op": "list"}) == {"state": "ready", "items": []})


if __name__ == "__main__":
    if sys.argv[1:2] == ["--demo-child"]:
        command, tag = json.load(sys.stdin)
        q.need(proof.record(Path(sys.argv[2]), Path(sys.argv[3]), command, tag))
        os._exit(77)
    for case in ("normal", "lost", "fee", "withdraw"):
        with tempfile.TemporaryDirectory() as tmp:
            play(Path(tmp).resolve(), case)
    print("실제 알림·주문 0건")
