"""One tailed update inside a disposable laboratory; never targets another PID."""

import json
import os
import signal
import sys
import time
from hashlib import sha256
from pathlib import Path


def run():
    # The launcher creates a new, private work directory and passes one parent PID.
    directory = Path.cwd()
    if not (
        sys.flags.isolated
        and sys.flags.no_site
        and sys.argv[1:] == ["--child"]
        and directory.parent == Path("/tmp")
        and directory.name.startswith("offerwatch-keepsake-")
        and directory.stat().st_uid == os.getuid()
        and not (directory.stat().st_mode & 0o077)
    ):
        raise SystemExit("Run the isolated lab launcher")
    job = json.load(sys.stdin)
    if job["parent"] != os.getppid() or job["stage"] not in (
        "before",
        "written",
        "committed",
        "retry",
    ):
        raise ValueError("Unrecognized job")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from tools import offerwatch_renew_keepsake as keeper

    db = directory / "state.sqlite"

    def emit(event):
        print(json.dumps([os.getpid(), time.monotonic_ns(), event]), flush=True)

    def mark(stage):
        emit(stage)
        if job["stage"] == stage:
            os.kill(os.getpid(), signal.SIGKILL)

    prior = job["prior"].encode() if job["prior"] else None
    raw = job["raw"].encode()
    emit("start")
    head = keeper.advance(db, raw, prior, hook=mark)
    if job["stage"] != "retry":
        raise ValueError("Requested hook never fired")
    emit("saved")
    packet = keeper.restore(db, head, raw, job["issued"], job["until"])
    again = keeper.advance(db, raw, prior, hook=mark)
    if head != again or packet != keeper.restore(
        db, again, raw, job["issued"], job["until"]
    ):
        raise ValueError("Second retry diverged")
    emit({"marker": head.decode(), "packet": sha256(packet).hexdigest()})


if __name__ == "__main__":
    run()
