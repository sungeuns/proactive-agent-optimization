"""Read-only private triage of merchant drop hints. A match cannot paint a price."""

import sys
from contextlib import closing

from . import offerwatch_renew_nowfeed_cli as merchant
from . import offerwatch_renew_watchtray as tray
from .offerwatch_renew_dailywatch import require
from .offerwatch_renew_offercheck import encode


def decision(db, raw, now):
    state = tray.load(db)
    if not state:
        return {"status": "retired"}
    w = state["watch"]
    last = w["row"]
    require(w["now"] <= tray.timestamp(now))
    if not raw:
        return {"status": "idle"}
    at = rev = 0
    candidate = False
    for note in merchant.lines(raw):
        selected = merchant.drops.choose(note, last["channel"], w["cap"])
        n, t = note["rev"], note["at"]
        require(n > rev and at < t <= now)
        at, rev = t, n
        if n < last["rev"]:
            require(t < last["at"])
        elif n == last["rev"]:
            require(t == last["at"] and last["amount"] == note["amount"])
            require(last["peaks"] and last["peaks"][0] == [n - 1, note["previous"]])
        else:
            require(t > last["at"])
            if n == last["rev"] + 1:
                require(note["previous"] == last["amount"])
            candidate = candidate or selected
    return {"status": "recheck" if candidate else "idle"}


def screen(path, raw, clock=tray.stamp):
    with closing(tray.connect(path)) as db:
        db.execute("BEGIN")
        return decision(db, raw, clock())


def main():
    try:
        op, path = sys.argv[1:]
        require(op == "trigger")
        view = screen(path, sys.stdin.buffer.read(merchant.MAX + 1))
        sys.stdout.buffer.write(encode(view) + b"\n")
        return 0
    except tray.BAD:
        print("hold", file=sys.stderr)
        return 2
