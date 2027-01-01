"""Instrument a disposable local DB. Holding a lock across a UI call is lab-only."""

import sys
from contextlib import closing

from .catch_renew_watchtray_worker import receive, send, tray


def main():
    with closing(tray.connect(sys.argv[1])) as db:
        event = receive()
        db.execute("BEGIN IMMEDIATE")
        state = tray.load(db)
        view = tray.step(state, "check", event, tray.stamp())
        db.execute("UPDATE tray SET body=? WHERE id=1", (tray.encode(state),))
        send("prepared", view)
        receive()
        db.commit()
        send("saved", view)
        receive()


if __name__ == "__main__":
    main()
