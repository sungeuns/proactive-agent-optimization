"""Run the local recovery exercise, or re-create subscriber cuts with --mqtt."""

import argparse
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from optional.lantern_persist_lab import CASES, transport
from tools.lantern_persist import PATHS, Inbox


def exercise(folder):
    path = Path(folder) / "local.db"
    with closing(sqlite3.connect(path)) as db:
        box = Inbox(db, "sync")
        if not box.receive(7):
            raise RuntimeError("Missing first revision")
    with closing(sqlite3.connect(path)) as db:
        box = Inbox(db, "sync")
        if box.receive(7) or box.receive(6):
            raise RuntimeError("Duplicate or older revision")
        todo = box.pending(permitted=True)
        if todo != 7:
            raise RuntimeError("Lost pending work")
        # A withdrawal arrives before the checking worker completes.
        box.receive(8)
        box.checked(todo)
    with closing(sqlite3.connect(path)) as db:
        box = Inbox(db, "sync")
        if box.pending(permitted=True) != 8:
            raise RuntimeError("Concurrent update lost")
        box.checked(8)
        if box.pending(permitted=True) is not None:
            raise RuntimeError("Work repeated")
        if box.pending(permitted=False) is not None or box.receive(9):
            raise RuntimeError("Ignored withdrawal of permission")
    print(
        "재시작 후 7번 보존 · 중복 및 역순 거절 · 확인 중 도착한 8번 보존 · 허가 철회 후 9번 무시"
    )


def mqtt():
    print("case", *PATHS)
    for kind in CASES:
        with TemporaryDirectory() as folder:
            capture = transport(kind, PATHS, folder, lambda n: None, lambda: None)
            status = []
            for path in PATHS:
                with closing(sqlite3.connect(Path(folder) / (path + ".db"))) as db:
                    second = capture["second"]
                    wake = Inbox(db, path).pending(
                        permitted=kind != "revoked",
                        resumed=bool(second),
                        session=bool(second and second[path]["session"]),
                    )
                    status.append({None: "-", 0: "refresh", 1: "saved"}[wake])
            print(kind, *status, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--mqtt", action="store_true", help="requires local Mosquitto + Paho 2.1.0"
    )
    opts = parser.parse_args()
    with TemporaryDirectory() as tmp:
        exercise(tmp)
    if opts.mqtt:
        mqtt()
