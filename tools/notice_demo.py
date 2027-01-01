"""Two authenticated local callbacks in a synthetic shop, no sockets or device output."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tools import handoff_demo as shop
from tools import notice as n
from tools.notice_window import Window

T = shop.T
WATCH = shop.POLICY["watch"]


def lane(mode, case):
    normal = case in ("urgent", "cancel")
    before = shop.FIRST if case == "waive" else shop.FREE
    after = shop.FREE if case == "waive" or normal else shop.FIRST
    store = shop.Shop(before, after, 450, (50, 50, 60, 60, 60), 30)
    edit = n.Edit.new([10])
    events = [(100, "opening"), (550, "unchanged" if normal else "saved")]
    if mode == "plain" or case == "urgent":
        events = []
    elif mode not in ("notice", "room"):
        events = events[1:]
    if case == "lost":
        events = [e for e in events if e[1] == "opening"]
    out = {"mode": mode, "screen": None, "withdrawn": False}

    def now():
        return T + store.now

    def send(alert, duration):
        out.update(screen=alert["sku"], first_ms=store.now - 200)
        return 1

    def close(handle):
        out["withdrawn"] = True
        out["closed_ms"] = store.now - 200

    def advance(ms):
        while events and events[0][0] <= ms:
            when, phase = events.pop(0)
            store.now = max(when, store.now)
            gate.receive(edit.packet(phase))
        store.now = max(store.now, ms)

    def owner(message, check):
        if message["state"] == "wait-ready":
            until = T + (800 if case == "urgent" else 1800)
            while True:
                advance(store.now)
                answer = gate.ready(T + 200, until)
                if answer is not None:
                    return answer
                advance(store.now + 1)
        advance(store.now)
        return gate.confirm()

    with (
        TemporaryDirectory() as tmp,
        patch.object(n.c, "millis", now),
        patch.object(n.h, "steady", lambda: store.now),
    ):
        home = Path(tmp).resolve() / "watch"
        store.now = -6000
        n.h.begin(home, shop.POLICY, "address")
        store.now = 0
        display = n.h.p.b.Display(send, close, clock=now, mono=now)
        owner_type = Window if mode in ("pace", "room") else n.Gate
        gate = owner_type(WATCH, display, mode, clock=now, mono=now)
        result = n.h.tick(home, owner, lambda _: store)
        advance(store.now + 150)
        gate.deliver(result)
        advance(store.now + 3200)
        out["state"] = result["state"]
        out["requests"] = len(store.traffic)
        out["restart"] = n.h.tick(home)["state"]
        result = out.copy()
        gate.stop()
    return result


def demo():
    return {
        "offline": True,
        "cases": {
            case: [lane(mode, case) for mode in (*n.MODES, "pace", "room")]
            for case in ("raise", "waive", "urgent", "cancel", "lost")
        },
    }


def main():
    import argparse

    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=["demo"])
    cli.parse_args()
    print(n.c.compact(demo()).decode())


if __name__ == "__main__":
    main()
