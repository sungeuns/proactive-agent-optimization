"""Single-host wait for a fresh due job. Never display or order from this result."""

import sqlite3
from contextlib import closing
from select import select
from time import monotonic


def wait_changed(job, wake_fd=None):
    """A dedicated, local one-shot pipe is optional. The caller owns all I/O."""
    from tools import offerwatch_renew_reopen as app

    state = app.due(job.path)
    if state["status"] != "due" or job.last is not None or job.done:
        return {"status": "recheck"}
    until = state["until"]
    deadline = monotonic() + min(5, max(0, until - app.w.now()) / 1000)
    path = app.w.safe_path(job.path)
    initial = path.stat()
    inputs = [job.source.child.stdout]
    if wake_fd is not None:
        inputs.append(wake_fd)
    with closing(
        sqlite3.connect(
            path.as_uri() + "?mode=ro", uri=True, timeout=0.1, isolation_level=None
        )
    ) as db:
        db.execute("PRAGMA trusted_schema=OFF")

        def stamp():
            return db.execute("PRAGMA data_version").fetchone()[0]

        version = stamp()
        while True:
            info = path.stat()
            if (info.st_dev, info.st_ino, info.st_mode, info.st_uid, info.st_nlink) != (
                initial.st_dev,
                initial.st_ino,
                initial.st_mode,
                initial.st_uid,
                1,
            ):
                return app.r.HOLD
            if app.w.now() >= until:
                return {"status": "closed"}
            if monotonic() >= deadline:
                return app.r.HOLD
            if job.last is None or job.source.changed():
                decision = job.poll()
                if decision is not None:
                    if (
                        decision["status"] == "ask"
                        and job.last is not None
                        and decision["revision"] == job.last[0]
                    ):
                        return decision
                    if decision["status"] in (
                        "skip",
                        "closed",
                        "revoked",
                        "hold",
                        "incomplete",
                    ):
                        return decision
                    return {"status": "recheck"}
            remaining = min(0.1, deadline - monotonic(), (until - app.w.now()) / 1000)
            ready, _, _ = select(inputs, [], [], max(0, remaining))
            if (wake_fd is not None and wake_fd in ready) or stamp() != version:
                # A write by any other connection means the decision needs rechecking.
                return {
                    "status": "revoked"
                    if app.due(path)["status"] == "revoked"
                    else "recheck"
                }
