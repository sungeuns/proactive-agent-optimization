"""In-process companion to Settle. Check the local device deadline before each private request."""

import time

from tools import settle as client


class Bounded:
    """Use one fresh instance with one Settle tick. The host supplies a trusted time limit."""

    def __init__(self, transport, available, reserve):
        self.transport = transport
        self.traffic = transport.traffic
        self.available = available
        self.reserve = reserve

    def __call__(self, path, token=None, payload=None):
        if path == client.p.wire.UPDATE:
            self.available(self.reserve)
        elif token is not None or payload is not None:
            self.available(0)
        return self.transport(path, token, payload)

    def again(self, token):
        self.available(0)
        return self.transport.again(token)


def tick(folder, owner, *, reserve=0, factory=client.p.wire.HTTPS, sleep=time.sleep):
    """The owner returns a local exclusive wall deadline in ms or False at wait-ready.
    On confirm-ready it must return a fresh boolean. Still check at actual display time.
    """
    client.require(type(reserve) is int and 0 <= reserve <= 15000)
    limits = None

    def available(needed):
        if (
            limits is None
            or client.c.millis() + needed >= limits[0]
            or client.h.steady() + needed >= limits[1]
        ):
            raise client.h.Denied

    def ask(msg, check):
        nonlocal limits
        if msg["state"] == "wait-ready":
            before = msg["before"]
            end = owner(msg.copy(), check)
            if end is False:
                return False
            client.require(type(end) is int and limits is None)
            end = min(end, before)
            mono = client.h.steady()
            remaining = end - check()
            if remaining <= reserve:
                return False
            limits = (end, mono + remaining)
            return True
        client.require(msg["state"] == "confirm-ready")
        available(0)
        ok = owner(msg.copy(), check)
        available(0)
        return ok is True

    def wrap(origin):
        return Bounded(factory(origin), available, reserve)

    out = client.tick(folder, "guard", owner=ask, factory=wrap, sleep=sleep)
    if out["alerts"]:
        try:
            available(0)
        except client.h.Denied:
            return {"state": "not-ready", "alerts": [], "hide": [], "next": None}
        a = out["alerts"][0]
        a["show_by"] = min(a["show_by"], limits[0] - 1)
    return out
