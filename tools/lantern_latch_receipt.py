"""Local handoff experiment. Trusted host owns permission, head, time and emitter.
Transport acceptance never confirms pixels or attention.
"""

import sqlite3
from bisect import bisect_right
from contextlib import closing, contextmanager
from pathlib import Path

from . import lantern_latch as inbox
from . import lantern_latch_continue as follow

f, need = follow.f, follow.need


@contextmanager
def locked(path):
    path = Path(path).absolute()
    f.safe(path)
    with (
        closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=2)) as db,
        db,
    ):
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA synchronous=FULL")
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            "SELECT state FROM device WHERE version=? AND length(state)<=8192",
            (follow.SCHEMA,),
        ).fetchone()
        need(row is not None)
        state = f.parse(row[0])
        yield state
        updated = f.encode(state)
        if updated != row[0]:
            need(len(updated) <= 8192)
            db.execute(
                "UPDATE device SET state=? WHERE version=?", (updated, follow.SCHEMA)
            )


def outcome(s, status, origin=None):
    return {"status": status, "origin": origin, "through": s["seq"]}


def select(s, notice, request, allowed):
    if s.get("closed"):
        return None, outcome(s, "withdrawn")
    pending = s["pending"]
    if not pending:
        record = s.get("receipt")
        if record is None or record["through"] != s["seq"]:
            return None, outcome(s, "empty")
        # Replay is a lookup for this exact episode and revision, never a new permit.
        f.fields(request, "take_once head proof")
        need(request["take_once"] is True)
        head, proof = request["head"], request["proof"]
        need(
            head == s["key"] | {"seq": s["seq"]} and proof["origin"] == record["origin"]
        )
        inbox.validate(notice, proof, head, proof["checked"])
        return None, record
    need(s["mode"] == "history")
    origin = pending["origin"]
    f.positive(origin)
    need(s.get("receipt", {}).get("origin", 0) < origin)
    need(pending["since"] < origin <= pending["through"] == s["seq"])
    f.fields(request, "take_once head proof")
    need(request["take_once"] is True)
    head, proof = request["head"], request["proof"]
    need(len(f.encode(request)) <= f.MAX and len(f.encode(notice)) <= f.MAX)
    need(head == s["key"] | {"seq": s["seq"]} and proof["origin"] == origin)
    edges = inbox.validate(notice, proof, head, proof["checked"])
    code = f.number(s["code"])
    index = bisect_right([int(d[0]) for d in notice["drops"]], code) - 1
    need(index >= 0)
    _, hi, old, first = notice["drops"][index]
    need(code <= int(hi) and old > s["cap"] >= first)
    price_index = bisect_right(edges, code) - 1
    need(price_index >= 0)
    _, end, high, total = proof["prices"][price_index]
    need(code <= int(end) and s["cap"] >= high >= total)
    need(total == pending["total"] == s["points"][-1][1])
    if allowed() is not True:
        return None, outcome(s, "denied", origin)
    stamp = f.now()
    stop = min(proof["expires"], proof["checked"] + inbox.WINDOW)
    if stamp >= proof["expires"]:
        return None, outcome(s, "expired", origin)
    if not proof["checked"] <= stamp < stop:
        return None, outcome(s, "stale", origin)
    card = {
        "sku": head["sku"],
        "sample_krw": total,
        "origin": origin,
        "through": s["seq"],
        "start_before_ms": stop,
        "use_before_ms": proof["expires"],
    }
    return card, outcome(s, "ready", origin)


def preview(path, notice, request, *, allowed):
    """Unsafe read-then-ack control only. Multiple callers can get the same card."""
    with locked(path) as s:
        return select(s, notice, request, allowed)


def deliver(path, notice, request, emit, *, allowed):
    """Commit before handoff. Never auto-retry an uncertain send."""
    need(callable(emit) and callable(allowed))
    with locked(path) as s:
        card, result = select(s, notice, request, allowed)
        if card is None:
            return result
        claim = result | {"status": "uncertain"}
        s.update(pending=None, receipt=claim)
    # A process exit in emit rolls the second transaction back to uncertainty.
    with locked(path) as s:
        if s.get("closed"):
            return outcome(s, "withdrawn")
        if s["seq"] != claim["through"] or s.get("receipt") != claim:
            return outcome(s, "superseded", claim["origin"])
        if (
            allowed() is True
            and request["proof"]["checked"] <= f.now() < card["start_before_ms"]
            and emit(card) is True
        ):
            s["receipt"] = claim | {"status": "accepted"}
        return s["receipt"]
