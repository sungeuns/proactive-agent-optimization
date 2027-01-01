"""Local outbox. A checker may stage a candidate but never receives a display grant."""

import argparse
import json
import secrets
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

if __package__:
    from . import offerwatch_renew_onecheck as gate
else:
    import runpy
    from types import SimpleNamespace

    gate = SimpleNamespace(**runpy.run_path(str(Path(__file__).with_name("share.py"))))

agent = gate.agent
lease = gate.lease
need = gate.need
IDENT = 0x4F573032
BOX = """CREATE TABLE box(
sku TEXT NOT NULL,event TEXT NOT NULL,revision TEXT NOT NULL,
state TEXT NOT NULL CHECK(state IN ('queued','checking','spent','rejected')),
token TEXT NOT NULL,began INTEGER NOT NULL,due INTEGER NOT NULL,
PRIMARY KEY(sku,event),UNIQUE(sku,revision)) WITHOUT ROWID"""
HOLD = {"state": "hold"}
DONE = {"state": "done"}
STALE = {"state": "stale"}


def revision(ticket):
    return json.dumps(ticket, separators=(",", ":"))


def validate(req):
    need(type(req) is dict)
    if req == {"op": "list"}:
        return
    if req.get("op") in ("take", "finish"):
        need("receivedAt" not in req)
        gate.valid(dict(req, op="claim" if req["op"] == "take" else "resolve"))
    else:
        gate.valid(req)


def initialize(con):
    con.execute("PRAGMA trusted_schema=OFF")
    con.execute("PRAGMA synchronous=FULL")
    con.execute("BEGIN IMMEDIATE")
    app = con.execute("PRAGMA application_id").fetchone()[0]
    tables = con.execute(
        "SELECT name,sql FROM sqlite_master WHERE sql IS NOT NULL ORDER BY name"
    ).fetchall()
    if not app and not tables:
        con.execute(f"PRAGMA application_id={IDENT}")
        con.execute(gate.SCHEMA)
        con.execute(BOX)
    else:
        need(app == IDENT and tables == [("box", BOX), ("work", gate.SCHEMA)])


def stage(con, path, req):
    key = req["sku"], req["event"]
    if req["op"] == "claim":
        row = con.execute(
            "SELECT state,revision FROM box WHERE sku=? AND event=?", key
        ).fetchone()
        if row and row[0] != "spent" and "receivedAt" in req:
            # A replacement must be independently registered and strictly newer.
            ticket = lease.ticket(path, key[0])
            if (
                ticket
                and ticket[1] == req["receivedAt"]
                and ticket[1] > json.loads(row[1])[1]
            ):
                con.execute("DELETE FROM box WHERE sku=? AND event=?", key)
                con.execute("DELETE FROM work WHERE sku=? AND event=?", key)
    result = gate.decide(con, path, req)
    if result["state"] != "won":
        return result
    # Both writes share one transaction. Queue only the binding, never the quote.
    cursor = con.execute(
        """INSERT INTO box SELECT sku,event,revision,'queued','',?,0
 FROM work WHERE sku=? AND event=? AND phase='accepted'""",
        (agent.clock(), *key),
    )
    need(cursor.rowcount == 1)
    return {"state": "queued"}


def pending(con, path):
    raw = agent.snapshot(path)
    doc = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=agent.unique)
    now = agent.clock()
    due = agent.due(doc, now)
    lookup = {r["sku"]: r for r in doc["watches"]}
    items = []
    for entry in due:
        sku = entry["sku"]
        row = lookup[sku]
        rev = revision(
            (sku, row["receivedAt"], row["hint"]["reviewAt"], row["until"], row["cost"])
        )
        rec = con.execute(
            """SELECT event,began FROM box WHERE sku=? AND revision=?
   AND state IN ('queued','checking')""",
            (sku, rev),
        ).fetchone()
        if rec:
            event, began = rec
            need(type(event) is str and agent.LABEL.fullmatch(event) and began <= now)
            items.append({"sku": sku, "event": event})
    need(raw == agent.snapshot(path))
    end = agent.clock()
    need(now <= end and due == agent.due(doc, end))
    return {"state": "ready", "items": items}


def present(con, path, req):
    key = req["sku"], req["event"]
    take = req["op"] == "take"
    unavailable = HOLD if take else STALE
    row = con.execute(
        """SELECT box.revision,box.state,box.token,box.began,box.due
 FROM box JOIN work USING(sku,event,revision) WHERE sku=? AND event=? AND phase='accepted'""",
        key,
    ).fetchone()
    if not row:
        return unavailable
    binding, state, token, began, due = row
    if state in ("spent", "rejected"):
        return DONE if take else STALE
    ticket = lease.ticket(path, key[0]) if take else lease._current(path, key[0])
    now = agent.clock()
    if (
        not ticket
        or revision(ticket) != binding
        or not max(began, ticket[1], ticket[2]) <= now < ticket[3]
    ):
        return unavailable
    if take:
        if now + ticket[4] >= ticket[3]:
            return HOLD
        if state == "checking" and now < due:
            return {"state": "wait", "until": due}
        code = secrets.token_hex(16)
        until = min(now + req["ttl"], ticket[3])
        con.execute(
            "UPDATE box SET state='checking',token=?,began=?,due=? WHERE sku=? AND event=?",
            (code, now, until, *key),
        )
        return {"state": "owner", "token": code, "until": until}
    if state != "checking" or token != req["token"] or now >= due:
        return STALE
    new, response = {
        "accept": ("spent", "won"),
        "reject": ("rejected", "rejected"),
        "retry": ("queued", "retry"),
    }[req["verdict"]]
    con.execute(
        "UPDATE box SET state=?,token='',began=?,due=0 WHERE sku=? AND event=?",
        (new, now, *key),
    )
    return {"state": response}


def request(db, path, req):
    """A won result permits one display attempt, subject to the final host checks."""
    try:
        validate(req)
        if req["op"] != "claim" and not Path(db).is_file():
            return HOLD.copy()
        target = gate.location(db, path)
        with closing(
            sqlite3.connect(target, timeout=0.45, isolation_level=None)
        ) as con:
            initialize(con)
            if req["op"] == "list":
                answer = pending(con, path)
            elif req["op"] in ("claim", "resolve"):
                answer = stage(con, path, req)
            else:
                answer = present(con, path, req)
            con.commit()
        if answer["state"] == "owner" and agent.clock() >= answer["until"]:
            return HOLD.copy()
        return answer.copy()
    except (
        OSError,
        ValueError,
        TypeError,
        sqlite3.Error,
        OverflowError,
        RuntimeError,
        IndexError,
        KeyError,
        RecursionError,
    ):
        return HOLD.copy()


def main():
    ap = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    ap.add_argument("db", type=Path)
    ap.add_argument("watch", type=Path)
    args = ap.parse_args()
    raw = sys.stdin.buffer.read(4097)
    try:
        need(len(raw) <= 4096)
        answer = request(
            args.db,
            args.watch,
            json.loads(raw.decode("utf-8"), object_pairs_hook=agent.unique),
        )
    except (ValueError, RecursionError, OverflowError):
        answer = HOLD
    print(json.dumps(answer, separators=(",", ":")))


if __name__ == "__main__":
    main()
