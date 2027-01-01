"""Local pilot for lost renewal tickets. The host must fence prior workers and revoke I/O."""

import hashlib
import re

from tools import offerwatch_renew_delivery as d

w, need = d.w, d.need


def _snapshot(s, t):
    """Bind the recovery decision to the entire reservation, including later attempts."""
    w.fields(
        s,
        "kind",
        "identity",
        "last",
        "until",
        "approved",
        "watches",
        "blocked",
        "pending",
    )
    need(s["kind"] == "renewal")
    approved = d.echo.fare.notice.scope(s["approved"])
    watches, blocked, p = s["watches"], s["blocked"], s["pending"]
    need(type(watches) is dict and set(watches) <= set(approved))
    need(type(blocked) is list and all(type(k) is str for k in blocked))
    need(len(set(blocked)) == len(blocked) and set(blocked) <= watches.keys())
    need(type(p) is dict)
    keys = ["ticket", "claimed", "read", "limit", "names", "armed", "attempts"]
    if p.get("armed") is not None:
        keys.append("valid")
    w.fields(p, *keys)
    d.echo.token(p["ticket"])
    need(type(p["read"]) is str and re.fullmatch(r"[a-f0-9]{64}", p["read"]))
    until = w.num(s["until"])
    claim = w.num(p["claimed"], 1, min(t, until - d.DISPLAY - 1))
    for watch in watches.values():
        w.fields(watch, "registered_ms", "last_shown_ms", "cap")
        start = w.num(watch["registered_ms"], 1, claim)
        if watch["last_shown_ms"] is not None:
            w.num(watch["last_shown_ms"], start, claim)
        w.num(watch["cap"])
    names, attempts = p["names"], p["attempts"]
    need(type(names) is list and len(names) <= w.num(p["limit"], 1, 100))
    need(set(d.echo.fare.notice.catalog.scope(names)) <= watches.keys() - set(blocked))
    need(type(attempts) is dict)
    if p["armed"] is None:
        need(not attempts)
    else:
        armed = w.num(p["armed"], claim, min(t, claim + 1000))
        valid = p["valid"]
        need(type(valid) is dict and attempts.keys() <= valid.keys() <= set(names))
        for name, row in valid.items():
            w.fields(row, "status", "sku", "total", "remove_by_ms", "start_before_ms")
            need(row["status"] == "matched" and row["sku"] == name)
            w.num(row["total"], 1, watches[name]["cap"])
            end = w.num(row["remove_by_ms"], 1, until)
            before = w.num(row["start_before_ms"], armed + 1, end - d.DISPLAY)
            if name in attempts:
                w.num(attempts[name], armed, min(t, before - 1))
    # Status reads advance the clock but convey no new authority.
    body = w.encode({k: v for k, v in s.items() if k != "last"})
    return hashlib.sha256(body.encode()).hexdigest()


def inspect(path, *, store, scope, consent, clock=d.now):
    """Return a private revision and counts. Does not expose the lost ticket."""
    need(consent is True)
    with d.ledger._transaction(path, store, scope, clock) as (s, t):
        revision = _snapshot(s, t)
        p = s["pending"]
        return {
            "snapshot": revision,
            "reserved": len(p["names"]),
            "attempted": len(p["attempts"]),
        }


def recover(
    path, *, store, scope, consent, snapshot, prior_fenced, send_revoked, clock=d.now
):
    """Close this exact reservation, without crediting any unverified display."""
    need(consent is True and prior_fenced is True and send_revoked is True)
    with d.ledger._transaction(path, store, scope, clock) as (s, t):
        need(type(snapshot) is str and snapshot == _snapshot(s, t))
        s["blocked"].extend(s["pending"]["attempts"])
        s["pending"] = None
        return d._summary(s)
