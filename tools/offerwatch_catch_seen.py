"""Private, single-host pilot for bounded checkout retries. No transport or alerts."""

import os
import secrets
import sqlite3
import stat
from contextlib import closing, contextmanager
from pathlib import Path

from tools import offerwatch_catch_echo_private as private
from tools import offerwatch_catch_echo_scan as scan

echo, w, need = scan.echo, scan.w, scan.need
now = echo.utc_ms


@contextmanager
def _transaction(path, store, scope, clock, *, initial=None, erase=False):
    path = Path(path).absolute()
    root = path.parent.lstat()
    need(
        stat.S_ISDIR(root.st_mode)
        and root.st_uid == os.getuid()
        and not root.st_mode & 0o077
    )
    identity = [w.sku(store), w.sku(scope)]
    if initial is not None:
        os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    info = path.lstat()
    need(
        stat.S_ISREG(info.st_mode)
        and info.st_uid == os.getuid()
        and stat.S_IMODE(info.st_mode) == 0o600
        and info.st_nlink == 1
    )
    with (
        closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=3)) as db,
        db,
    ):
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA secure_delete=ON")
        db.execute("BEGIN IMMEDIATE")
        t = w.num(clock()) if not erase else 0
        if initial is not None:
            db.execute(
                "CREATE TABLE watch(id INTEGER PRIMARY KEY CHECK(id=1), body BLOB NOT NULL)"
            )
            state = initial | {"identity": identity, "last": t}
            db.execute("INSERT INTO watch VALUES(1,X'')")
        else:
            row = db.execute("SELECT body FROM watch WHERE id=1").fetchone()
            need(row and row[0])
            state = w.read(row[0])
            need(state["identity"] == identity)
        if not erase:
            need(state["last"] <= t < state["until"])
            state["last"] = t
        yield state, t
        raw = b"" if erase else w.encode(state).encode()
        need(len(raw) <= 131072)
        db.execute("UPDATE watch SET body=? WHERE id=1", (raw,))


def _summary(s):
    return {
        "remaining": s["remaining"],
        "visible": len(s["visible"]),
        "blocked": len(s["blocked"]),
        "pending": s["pending"] is not None,
    }


def open_watch(
    path,
    *,
    store,
    scope,
    approved,
    watches,
    cap,
    until_ms,
    budget,
    consent,
    kr_single,
    retry_missed=False,
    clock=now,
):
    """One private path per approved context. Never replace a lost ledger automatically."""
    need(consent is True and kr_single is True and type(retry_missed) is bool)
    names = echo.fare.notice.catalog.scope(watches)
    need(set(names) <= set(echo.fare.notice.scope(approved)))
    initial = {
        "approved": approved,
        "watches": names,
        "cap": w.num(cap),
        "until": w.num(until_ms),
        "remaining": w.num(budget, 1, 200),
        "retry": retry_missed,
        "visible": [],
        "blocked": [],
        "pending": None,
    }
    with _transaction(path, store, scope, clock, initial=initial) as (s, _):
        return _summary(s)


def status(path, *, store, scope, clock=now):
    with _transaction(path, store, scope, clock) as (s, _):
        return _summary(s)


def cancel(path, *, store, scope, clock=now):
    """Invalidate even after expiry or a clock rollback. The host withdraws pending UI."""
    with _transaction(path, store, scope, clock, erase=True):
        return {"status": "cancelled"}


def _terms(s, name, item):
    if item and item["status"] == "timed" and item["fee"] is not None:
        return [
            name,
            s["approved"][name],
            item["unit"],
            item["fee"],
            item["start_ms"],
            item["end_ms"],
        ]


def _items(s, read, store, t, consent, origin_current, kr_single):
    need(consent is True and kr_single is True and origin_current is True)
    need(type(read) is echo.Read and read.store == store)
    need(read.scope == tuple(sorted(s["approved"].items())))
    need(
        w.num(read.requested_ms)
        <= w.num(read.observed_ms)
        <= t
        <= read.requested_ms + 1000
    )
    return echo.fare.snapshot(s["approved"], read.raw)


def claim(
    path, read, *, store, scope, limit, consent, origin_current, kr_single, clock=now
):
    """Reserve before opening carts. An interrupted claim stays pending until resolved."""
    with _transaction(path, store, scope, clock) as (s, t):
        need(s["pending"] is None)
        items = _items(s, read, store, t, consent, origin_current, kr_single)
        plan = scan.rebuild(
            read,
            store=store,
            origin_current=True,
            now_ms=t,
            consent=True,
            kr_single=True,
            watches=s["watches"],
            previous=[],
            cap=s["cap"],
            limit=100,
        )
        terms = {}
        for name in plan["check"]:
            key = _terms(s, name, items[name])
            if (
                key
                and key not in s["visible"]
                and name not in s["blocked"]
                and key[2] + key[3] <= s["cap"]
                and t + echo.fare.notice.batch.DISPLAY_MS < s["until"]
            ):
                terms[name] = key
        count = min(w.num(limit, 0, 100), s["remaining"], len(terms))
        names = list(terms)[:count]
        ticket = None
        if names:
            ticket = secrets.token_hex(16)
            s["remaining"] -= count
            s["pending"] = {
                "ticket": ticket,
                "claimed": t,
                "terms": {n: terms[n] for n in names},
                "armed": None,
            }
        return {
            "ticket": ticket,
            "check": names,
            "deferred": list(terms)[count:],
            **_summary(s),
        }


def _pending(s, ticket):
    p = s["pending"]
    need(p and secrets.compare_digest(echo.token(ticket), p["ticket"]))
    return p


def arm(
    path,
    read,
    *,
    store,
    scope,
    ticket,
    entries,
    consent,
    origin_current,
    kr_single,
    clock=now,
):
    """Compare a second in-memory read after the carts. Check live consent again at display."""
    with _transaction(path, store, scope, clock) as (s, t):
        p = _pending(s, ticket)
        need(
            p["armed"] is None
            and type(entries) is dict
            and entries.keys() <= p["terms"].keys()
        )
        items = _items(s, read, store, t, consent, origin_current, kr_single)
        out = private.review_selected(
            read,
            store=store,
            entries=entries,
            now_ms=t,
            consent=True,
            origin_current=True,
            kr_single=True,
        )
        valid = {}
        for n, a in out.items():
            if a["status"] != "matched":
                continue
            deadline = min(a["remove_by_ms"], s["until"])
            start = min(
                a["start_before_ms"], deadline - echo.fare.notice.batch.DISPLAY_MS
            )
            if (
                entries[n]["bill"]["checked_ms"] < p["claimed"]
                or start <= t
                or _terms(s, n, items.get(n)) != p["terms"][n]
            ):
                out[n] = {"status": "hold"}
                continue
            a.update(start_before_ms=start, remove_by_ms=deadline)
            valid[n] = a
        p.update(armed=t, valid=valid)
        return out


def guard(path, *, store, scope, ticket, sku, consent, clock=now):
    """Live veto only. A positive answer does not reserve another send."""
    with _transaction(path, store, scope, clock) as (s, t):
        p = _pending(s, ticket)
        need(consent is True and p["armed"] and sku in p["valid"])
        return t < p["valid"][sku]["start_before_ms"]


def finish(path, *, store, scope, ticket, outcomes, consent, clock=now):
    """Host supplies trustworthy evidence. Omit every uncertain item to quarantine it."""
    with _transaction(path, store, scope, clock) as (s, t):
        p = _pending(s, ticket)
        need(
            consent is True
            and type(outcomes) is dict
            and outcomes.keys() <= p.get("valid", {}).keys()
        )
        for name, key in p["terms"].items():
            if name not in outcomes:
                s["blocked"].append(name)
                continue
            a = p["valid"][name]
            row = outcomes[name]
            if row["status"] == "visible":
                w.fields(row, "status", "total", "first_ms", "last_ms", "clear_ms")
                first, last, clear = (
                    w.num(row[k]) for k in ("first_ms", "last_ms", "clear_ms")
                )
                need(
                    w.num(row["total"]) == a["total"]
                    and p["armed"] <= first < a["start_before_ms"]
                    and first + 3000 <= last <= clear <= t
                    and clear < a["remove_by_ms"]
                )
                s["visible"].append(key)
            else:
                w.fields(row, "status", "withdrawn", "cleared_ms")
                need(
                    row["status"] == "missed"
                    and row["withdrawn"] is True
                    and p["armed"] <= w.num(row["cleared_ms"]) <= t
                    and row["cleared_ms"] < a["remove_by_ms"]
                )
                if not s["retry"]:
                    s["blocked"].append(name)
        s["pending"] = None
        return _summary(s)
