"""Open a fresh connection per input. Never access an external calendar."""

import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools.lantern_chime import Notice, parse
from tools.lantern_chime_inbox import Inbox
from tools.lantern_chime_seller import SAMPLE, SAMPLE_TIME, export, utc


def demo():
    start = utc(SAMPLE_TIME)
    source = "store-1"
    uid = "ow-LEAD-B@shop.invalid"
    current = export(SAMPLE.read_bytes(), now=start)
    item = parse(current, uid)
    rows = SAMPLE.read_bytes().splitlines()
    old = export(b"\n".join([rows[0], rows[-1]]), now=start)
    cancel = Notice(uid, 4, start, item.check, True).render("ical", approved=True)
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "agent.sqlite"
        with closing(sqlite3.connect(path)) as db:
            Inbox.enroll(db, source, uid, start, start + 7200000, allowed=True)
        for i, raw in enumerate(
            (current, old, current, cancel, current, None, current)
        ):
            with closing(sqlite3.connect(path)) as db:
                out = Inbox(db, source, uid).observe(
                    start + i, allowed=i != 5, source=source, raw=raw
                )
                print(json.dumps(out, sort_keys=True))


if __name__ == "__main__":
    if len(sys.argv) != 1:
        raise SystemExit(2)
    demo()
