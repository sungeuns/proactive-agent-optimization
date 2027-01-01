"""Short-lived local wake/ack channel. Use fresh pipes for each new child."""

import select
import sys
import time
from pathlib import Path


class Retry:
    def __init__(self):
        self.number = 0
        self.due = None

    def advance(self, now, changed, acknowledgments):
        if changed:
            self.number += 1
            self.due = now + 0.150
            return self.number
        if self.number in acknowledgments:
            self.due = None
        if self.due is not None and now >= self.due:
            self.due = None
            return self.number
        return None


def follow(kit, db, csv):
    import os

    from watch import observer

    monitor = observer(kit, db, csv)
    counter = Retry()
    data = b""
    fd = sys.stdin.fileno()
    review = 0
    while True:
        now = time.monotonic()
        until = min(review, counter.due) if counter.due is not None else review
        received = set()
        if select.select([fd], [], [], max(0, until - now))[0]:
            chunk = os.read(fd, 4096)
            if not chunk:
                return
            lines = (data + chunk).split(b"\n")
            data = lines.pop()
            kit.need(len(data) <= 16)
            for line in lines:
                kit.need(line.isdigit() and len(line) <= 16)
                received.add(int(line))
        changed = False
        if time.monotonic() >= review or (
            counter.due is not None and time.monotonic() >= counter.due
        ):
            changed = bool(monitor.updates())
            review = time.monotonic() + kit.rpc.INTERVAL
        token = counter.advance(time.monotonic(), changed, received)
        if token is not None:
            print(token, flush=True)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("relay.py ABS_DB ABS_CSV")
    here = Path(__file__).resolve().parent
    app = here / "OfferWatch-Roster.pyz"
    if not app.is_file() or app.is_symlink():
        raise SystemExit("Keep the trusted app and scripts together")
    sys.path[:0] = [str(app), str(here)]
    from tools import offerwatch_renew_roster

    follow(offerwatch_renew_roster, *sys.argv[1:])
