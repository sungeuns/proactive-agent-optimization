"""Real-clock timeout of the packaged direct action on synthetic watch files."""

import argparse
import os
import pty
import select
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from tools import lantern_latch_pulse_review as terminal

from . import lantern_latch_pulse_confirm_trial as t
from . import lantern_latch_pulse_review_kit as kit

q = t.q
FILE = q.BASE / "lantern-latch-pulse-review-timeout.json"


def measure():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        dbs = t.setup(root)
        before = [db.read_bytes() for db in dbs]
        blob = kit.build()
        path = root / kit.NAME
        path.write_bytes(blob)
        args = [
            sys.executable,
            "-I",
            "-B",
            "-c",
            t.MARKER,
            path,
            "--source",
            "shop.db",
            "--device",
            "agent.db",
            "--series",
            "Cafe",
        ]
        master, slave = pty.openpty()
        try:
            with (
                tempfile.TemporaryFile(dir=root) as audit,
                subprocess.Popen(
                    args,
                    cwd=root,
                    stdin=slave,
                    stdout=slave,
                    stderr=audit,
                    env={"HOME": tmp, "TMPDIR": tmp, "PATH": "/usr/bin:/bin"},
                ) as proc,
            ):
                try:
                    page = b""

                    def until(marker, limit):
                        nonlocal page
                        end = time.monotonic() + limit
                        while marker not in page:
                            q.require(
                                len(page) < 4096
                                and select.select(
                                    [master], [], [], max(0, end - time.monotonic())
                                )[0]
                            )
                            page += os.read(master, 4096)

                    until(b"> ", 8)
                    start = time.monotonic()
                    q.require(not os.pread(audit.fileno(), 1, 0))
                    until(terminal.RESULT["ko"][2].encode(), 40)
                    elapsed = round((time.monotonic() - start) * 1000)
                    q.require(
                        proc.wait(timeout=5) == 1 and not os.pread(audit.fileno(), 1, 0)
                    )
                    q.require(before == [db.read_bytes() for db in dbs])
                    q.require(29900 <= elapsed <= 40000)
                    return {
                        "sha256": q.digest(blob),
                        "timeout_ms": elapsed,
                        "sqlite_opens": 0,
                        "exit": proc.returncode,
                        "files_unchanged": True,
                    }
                finally:
                    if proc.poll() is None:
                        proc.kill()
                        proc.wait()
        finally:
            os.close(master)
            os.close(slave)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    if parser.parse_args().replay:
        print(measure())
    else:
        import json

        raw = FILE.read_bytes()
        doc = json.loads(raw)
        t.q.require(
            t.q.digest(raw)
            == "a3767954f76ee558242b65eb59c6433c1d59e96ee406252ac3af7890f4d64fae"
        )
        t.q.require(
            doc
            == {
                "sha256": q.digest(kit.build()),
                "timeout_ms": doc["timeout_ms"],
                "sqlite_opens": 0,
                "exit": 1,
                "files_unchanged": True,
            }
        )
        t.q.require(29900 <= doc["timeout_ms"] <= 40000)
        print(doc)
