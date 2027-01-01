"""Isolate the UI host and its one-shot writer. Only disposable children exit."""

import json
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_queueonce_witness as proof

from . import catch_renew_queueonce_live as lab
from . import catch_renew_queueonce_worker as worker
from .catch_renew_wave_live import NS, need

APPS = ("intact", "lost", "host", "closed", "lower", "fee", "revoke", "during")
PAIRS = [(f, m) for f in ("html", "json") for m in ("ack", "mark", "mark", "ack")]
MODULE = "optional.catch_renew_queueonce_proof_live"


def store():
    db, file, req, mark, cut = json.load(sys.stdin)
    if mark:
        ok = proof.record(db, file, req, mark)
    else:
        ok = proof.queue.request(db, file, req)["state"] == "won"
    need(ok)
    if cut:
        os._exit(77)
    print("ok")


def host(cmd):
    method = cmd["method"]
    scene = cmd["scene"]
    role = cmd["role"]
    extra = {}
    orig = worker.emit
    ask = worker.queue.request

    def call(db, path, req, mark=None):
        start = NS()
        p = subprocess.run(
            [sys.executable, "-B", "-S", "-m", MODULE, "store"],
            input=json.dumps([str(db), str(path), req, mark, scene == "lost"]).encode(),
            stdout=subprocess.PIPE,
            timeout=5,
            check=False,
        )
        extra["writer"] = [start, NS(), p.returncode]
        need(p.returncode in (0, 77))
        if scene == "during":
            doc = json.loads(path.read_bytes())
            doc["watches"][0]["state"] = "revoked"
            path.write_text(json.dumps(doc))
            extra["revoked"] = NS()
        return p.returncode == 0 and p.stdout == b"ok\n"

    def handle(db, path, req):
        if req["op"] != "finish" or req["verdict"] != "accept":
            return ask(db, path, req)
        if method == "ack":
            returned = call(db, path, req)
            return {"state": "won" if returned else "hold"}
        return proof.finish(
            db,
            path,
            {"sku": req["sku"], "event": req["event"]},
            req["token"],
            commit=call,
        )

    def emit(row, exit_code=0):
        row.update(extra)
        orig(row, exit_code)

    if role != "stage":
        cmd["role"] = "render"
        cmd["scene"] = {"host": "spent", "closed": "after"}.get(scene, scene)
    cmd["method"] = "queue"
    with (
        patch.object(worker.queue, "request", handle),
        patch.object(worker, "emit", emit),
    ):
        worker.worker(cmd)


def child(cmd):
    start = NS()
    result = subprocess.run(
        [sys.executable, "-B", "-m", MODULE, "host"],
        input=json.dumps(cmd).encode(),
        stdout=subprocess.PIPE,
        timeout=12,
        check=False,
    )
    need(result.returncode in (0, 73, 74, 76))
    closed = NS()
    row = {
        **json.loads(result.stdout),
        "code": result.returncode,
        "start": start,
        "closed": closed,
    }
    if cmd["role"] == "retry":
        path = Path(cmd["path"])
        row["later"] = proof.queue.request(
            path.with_suffix(".db"), path, {"op": "list"}
        )
    return row


if __name__ == "__main__":
    mode = sys.argv[1]
    if mode == "store":
        store()
    elif mode == "host":
        host(json.load(sys.stdin))
    else:
        old = lab.old
        with (
            patch.object(lab, "ARMS", PAIRS),
            patch.object(lab, "CASES", APPS),
            patch.object(lab, "child", child),
            patch.object(old.base, "study", old.study),
            patch.object(old.d, "LANES", range(8)),
            patch.object(old, "run", lab.run),
        ):
            old.base.main(mode)
