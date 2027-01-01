"""A live display host can identify its own interrupted grant writer. Local only."""

import json
import re
import runpy
import secrets
import sqlite3
import subprocess
import sys
from contextlib import closing, contextmanager
from pathlib import Path
from types import SimpleNamespace

if __package__:
    from . import offerwatch_renew_queueonce as queue
else:
    queue = SimpleNamespace(
        **runpy.run_path(str(Path(__file__).with_name("dispatch.py")))
    )
need = queue.need
ERRORS = (
    OSError,
    sqlite3.Error,
    ValueError,
    TypeError,
    RuntimeError,
    OverflowError,
    KeyError,
    RecursionError,
    subprocess.SubprocessError,
)


@contextmanager
def transaction(db, path):
    need(Path(db).is_file())
    with closing(
        sqlite3.connect(
            queue.gate.location(db, path), timeout=0.45, isolation_level=None
        )
    ) as con:
        queue.initialize(con)
        yield con
        con.commit()


def record(db, path, req, mark):
    """Writer side. Never calls a display function, even on success."""
    queue.validate(req)
    need(
        req["op"] == "finish"
        and req["verdict"] == "accept"
        and re.fullmatch("[a-f0-9]{48}", mark)
    )
    with transaction(db, path) as con:
        ans = queue.present(con, path, req)
        if ans["state"] != "won":
            return False
        cur = con.execute(
            "UPDATE box SET token=? WHERE sku=? AND event=? AND state='spent' AND token=''",
            ("host-" + mark, req["sku"], req["event"]),
        )
        need(cur.rowcount == 1)
    return True


def writer(db, path, req, mark):
    # All secrets use the private pipe. There is no writer-to-display path.
    args = [sys.executable, "-B", "-S"]
    if __package__:
        args += ["-m", __name__]
    else:
        args += ["-I", str(Path(__file__).resolve())]
    result = subprocess.run(
        [*args, str(db), str(path)],
        input=json.dumps([req, mark]).encode(),
        capture_output=True,
        timeout=3,
        check=False,
    )
    return result.returncode == 0 and result.stdout == b"recorded\n"


def finish(db, path, key, token, *, commit=writer):
    """After checking the cart. A surviving host takes its own grant exactly once.

    A new call uses a new mark, even on the same host. Previous attempts are
    never replayed. The caller must still enforce the latest terms and consent.
    """
    try:
        need(type(key) is dict and set(key) == {"sku", "event"})
        req = {**key, "op": "finish", "token": token, "verdict": "accept"}
        queue.validate(req)
        ticket = queue.lease._current(path, key["sku"])
        need(ticket)
        mark = secrets.token_hex(24)
        try:
            answered = commit(db, path, req, mark) is True
        except ERRORS:
            answered = False
        with transaction(db, path) as con:
            need(ticket == queue.lease._current(path, key["sku"]))
            cur = con.execute(
                """UPDATE box SET token='' WHERE sku=? AND event=? AND revision=?
    AND state='spent' AND token=? AND began<=?""",
                (
                    key["sku"],
                    key["event"],
                    queue.revision(ticket),
                    "host-" + mark,
                    queue.agent.clock(),
                ),
            )
            need(cur.rowcount == 1)
        need(ticket == queue.lease._current(path, key["sku"]))
        return {"state": "won", "writerAnswered": answered}
    except ERRORS:
        return {"state": "hold"}


def main():
    try:
        need(len(sys.argv) == 3)
        raw = sys.stdin.buffer.read(4097)
        need(len(raw) <= 4096)
        req, mark = json.loads(raw, object_pairs_hook=queue.agent.unique)
        if record(Path(sys.argv[1]), Path(sys.argv[2]), req, mark):
            print("recorded")
            return
    except ERRORS:
        pass
    print("hold")


if __name__ == "__main__":
    main()
