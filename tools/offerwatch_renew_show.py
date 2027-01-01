"""Experimental conditional acknowledgements for a single private Pocket inbox.

The local display observer is trusted. A claim permits one host to try, and an
acknowledgement records sampled visibility, never human attention.
"""

import secrets
import sqlite3
import time
from contextlib import closing

from tools import offerwatch_renew_pocket as watch

MINIMUM = 1000
GAP = 150


def monotonic():
    return time.monotonic_ns() // 1000000


def same(left, right):
    if type(left) is not type(right):
        return False
    if type(left) is dict:
        return left.keys() == right.keys() and all(
            same(v, right[k]) for k, v in left.items()
        )
    return type(left) in (int, str) and left == right


def identity(d):
    return [d["scope"], d["anchor"], d["ready"]]


def live(d, handle, at, tick):
    slot = d.get("display")
    if not slot or not slot["current"] or not d["active"]:
        return False
    if not same(slot["current"], handle) or slot["binding"] != identity(d):
        return False
    elapsed = tick - slot["tick"]
    return (
        slot["started"] <= at < handle["lease_until"]
        and 0 <= elapsed < handle["lease_until"] - slot["started"]
        and abs((at - slot["started"]) - elapsed) <= GAP
        and same(watch.visible(d, at), handle["message"])
    )


def install(path):
    """Drop a grant in the same commit in which a Pocket writer clears its offer."""
    with watch.local(path, readonly=True):
        pass
    with closing(
        sqlite3.connect(watch.safe_path(path).as_uri() + "?mode=rw", uri=True)
    ) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("SELECT json_remove('{}','$.display')")
        db.execute("""CREATE TRIGGER IF NOT EXISTS show_clear_v1
        AFTER INSERT ON watch
        WHEN json_extract(NEW.data, '$.ready') IS NULL
         AND json_extract(NEW.data, '$.display') IS NOT NULL
        BEGIN
          UPDATE watch SET data=json_remove(NEW.data, '$.display') WHERE id=NEW.id;
        END""")
        db.commit()


def claim(path, ttl=2600):
    watch.need(watch.p.number(ttl, 30001, MINIMUM + 1))
    install(path)
    with watch.local(path) as d:
        at, tick = watch.now(), monotonic()
        msg = watch.visible(d, at)
        if msg["status"] != "ready":
            return {"status": "empty"}
        slot = d.get("display")
        key = identity(d)
        if slot and slot["binding"] == key:
            if slot["current"] and at < slot["current"]["lease_until"]:
                if live(d, slot["current"], at, tick):
                    return {"status": "busy"}
                return {"status": "late"}
            event = slot["event"]
        else:
            event = secrets.token_hex(16)
        limit = min(msg["until"], at + ttl)
        if limit - at <= MINIMUM:
            return {"status": "late"}
        handle = {
            "status": "claimed",
            "event": event,
            "owner": secrets.token_hex(16),
            "lease_until": limit,
            "message": msg,
        }
        d["display"] = {
            "event": event,
            "binding": key,
            "current": handle,
            "started": at,
            "tick": tick,
        }
        return handle


def check(path, handle):
    with watch.local(path, readonly=True) as d:
        return live(d, handle, watch.now(), monotonic())


def release(path, handle):
    with watch.local(path) as d:
        if not live(d, handle, watch.now(), monotonic()):
            return False
        d["display"]["current"] = None
        return True


def proof(d, handle, samples, at, tick):
    if type(samples) is not list or not 2 <= len(samples) <= 30001:
        return None
    if not all(type(t) is int for t in samples):
        return None
    slot = d["display"]
    if tick - slot["tick"] < MINIMUM:
        return None
    duration = samples[-1] - samples[0]
    if not (
        slot["started"] <= samples[0]
        and samples[-1] <= at
        and MINIMUM <= duration <= tick - slot["tick"] + 1
    ):
        return None
    largest = 0
    for i, x in enumerate(samples[1:]):
        gap = x - samples[i]
        if not 0 < gap <= GAP:
            return None
        largest = max(gap, largest)
    return {
        "status": "confirmed",
        "event": handle["event"],
        "revision": d["ready"]["revision"],
        "first": samples[0],
        "last": samples[-1],
        "count": len(samples),
        "gap": largest,
    }


def finish(path, handle, samples):
    with watch.local(path) as d:
        at, tick = watch.now(), monotonic()
        if not live(d, handle, at, tick):
            return {"status": "stale"}
        stamp = proof(d, handle, samples, at, tick)
        if stamp is None:
            return {"status": "insufficient"}
        at2, tick2 = watch.now(), monotonic()
        if at2 < at or tick2 < tick or not live(d, handle, at2, tick2):
            return {"status": "stale"}
        d["receipt"] = stamp
        d["anchor"] = d["ready"]["revision"]
        d["rows"] = d["rows"][-1:]
        d["ready"] = d["pending"] = None
        d.pop("display")
        return stamp


def receipt(path, event):
    with watch.local(path, readonly=True) as d:
        saved = d.get("receipt")
        if saved and type(event) is str and event == saved["event"]:
            return saved
        return {"status": "empty"}
