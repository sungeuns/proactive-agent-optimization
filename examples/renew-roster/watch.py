"""Wake a trusted local host without including product or budget data in the signal."""

import sys
import time
from pathlib import Path


def observer(kit, db, csv):
    class Monitor(kit.Session):
        # One process, one immutable seller file at a time. No cached decisions.
        snapshot = None

        def query(self):
            stamp = kit.signature(self.path)
            if self.snapshot is None or self.snapshot[0] != stamp:
                text, stamp = kit.stable(self.path)
                self.snapshot = stamp, kit.parse(text)
            with kit.device(self.db) as d:
                items = kit.project(d, *self.snapshot[1], kit.w.now())
                kit.need(kit.signature(self.path) == stamp)
            now = kit.w.now()
            items = [x for x in items if x["until"] > now + 1000]
            self.expiry = min((x["until"] - 1000 for x in items), default=None)
            return kit.p.pack(items)

    session = Monitor(db, csv)
    # No subscription acknowledgements or data cached across restarts.
    session.listeners[None] = -1
    return session


def follow(kit, db, csv):
    session = observer(kit, db, csv)
    while True:
        if session.updates():
            print("check", flush=True)
        time.sleep(kit.rpc.INTERVAL)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("watch.py ABS_DB ABS_CSV")
    exe = Path(__file__).resolve().with_name("OfferWatch-Roster.pyz")
    if not exe.is_file() or exe.is_symlink():
        raise SystemExit("Keep watch.py next to OfferWatch-Roster.pyz")
    sys.path.insert(0, str(exe))
    from tools import offerwatch_renew_roster

    follow(offerwatch_renew_roster, *sys.argv[1:])
