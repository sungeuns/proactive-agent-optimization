"""One cold seller process, or one independent private device process."""

import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

from tools import offerwatch_renew_keepsake as side
from tools import offerwatch_renew_resume_device as device
from tools.offerwatch_renew_clock import parse_price

u = side.u
feed = side.feed
need = side.need


def save(db, body):
    old = body.get("head")
    head = side.advance(db, body["csv"].encode(), old.encode() if old else None)
    with closing(sqlite3.connect(db)) as c:
        snap, size = c.execute(
            "SELECT head,length(payload) FROM snapshot WHERE id=1"
        ).fetchone()
    need(snap == head)
    return {"head": head.decode(), "bytes": size, "db": db.stat().st_size}


def seller(db, body, method):
    curr = body["current"].encode()
    issued, end = body["at"], body["until"]
    if method in ("compact", "stale"):
        try:
            packet = side.restore(db, body["head"].encode(), curr, issued, end)
        except ValueError:
            need(method == "stale")
            return {"blocked": True}
    elif method == "archive":
        packet = None
        for raw, at in body["archive"]:
            packet = feed.publish(packet, raw.encode(), at, end)
        packet = feed.publish(packet, curr, issued, end)
    elif method == "previous":
        return {"previous": body["previous"]}
    elif method == "bit":
        return {"bitmap": body["bitmap"], "first": body["first"]}
    else:
        need(method == "now")
        return {}
    return {"packet": packet.decode(), "stamp": feed.marker(packet).decode()}


def reader(db, body, fmt, method):
    totals = {}
    for k, document in body["prices"].items():
        unit, end = parse_price(document, fmt)
        need(end == body["until"])
        totals[k] = unit + 4000
    info = body["public"]
    if "packet" in info:
        packet = info["packet"].encode()
        p = feed.decode(packet)
        need(
            p["until"] == body["until"]
            and totals == {k: feed.total(v) for k, v in p["items"].items()}
        )
        checked = device.apply(db, "check", packet=packet, head=info["stamp"].encode())
        return {"picked": [r["sku"] for r in checked["items"]], "held": 0}
    with closing(sqlite3.connect(db)) as c:
        watches = json.loads(
            c.execute("SELECT body FROM local_watch WHERE id=1").fetchone()[0]
        )["watches"]
    chosen = []
    held = 0
    for i, k in enumerate(sorted(totals)):
        if k not in watches:
            continue
        w = watches[k]
        cap = w["cap"]
        if method == "stale":
            need(info == {"blocked": True})
            held += 1
            continue
        if totals[k] > cap:
            continue
        if method == "bit":
            if w["joined"] != 1 or cap != info["first"][k]:
                held += 1
                continue
            if not int(info["bitmap"], 16) & (1 << i):
                continue
        elif method == "previous":
            amount = info["previous"][k]
            if amount is None or amount <= cap:
                continue
        else:
            need(method == "now")
        chosen.append(k)
    return {"picked": chosen, "held": held}


if __name__ == "__main__":
    op, db, method, fmt = sys.argv[1:]
    body = json.load(sys.stdin)
    if op == "save":
        out = save(Path(db), body)
    elif op == "seller":
        out = seller(Path(db), body, method)
    else:
        need(op == "reader")
        out = reader(Path(db), body, fmt, method)
    sys.stdout.buffer.write(u.pack(out))
