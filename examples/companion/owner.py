"""One opt-in for one fixed lab offer in a private, local SQLite file.

All participants must share that file and use the same trusted sale clock and
interval. The controller creates a new private directory for each exercise.
Never replace a live file. The database contains only one consent state.

Only the tick that commits a claim may perform its side effect. A crash can
lose an opportunity. In-flight states are never replayed, even when a crash
preceded the call. A tick after the deadline marks them uncertain. A positive
notification ID means accepted by the display service, not seen by a human.
"""

import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

_OFFER = {
    "sku": "UTC",
    "code": "save10",
    "count": 1,
    "currency": "KRW",
    "total": 90000,
    "shipping": 0,
    "tax": 0,
    "discount": 10000,
    "rev": 1,
}


def _confirmed(q, revision):
    expected = {**_OFFER, "rev": revision}
    return (
        type(q) is dict
        and q.keys() == _OFFER.keys()
        and all(type(q[k]) is type(v) and q[k] == v for k, v in expected.items())
    )


def _state(db):
    return db.execute("SELECT status FROM watch WHERE id=1").fetchone()[0]


def _set(db, status):
    db.execute("UPDATE watch SET status=? WHERE id=1", (status,))
    return _view(status)


def _view(status, ok=True):
    return {"ok": ok, "status": status}


def _clock(now):
    value = now()
    if type(value) is not int or value < 0:
        raise ValueError("Expected nonnegative clock in milliseconds")
    return value


class Owner:
    def __init__(self, path):
        self.path = Path(path).absolute()
        with self._transaction() as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS watch "
                "(id INTEGER PRIMARY KEY CHECK(id=1), status TEXT NOT NULL)"
            )
            db.execute("INSERT OR IGNORE INTO watch VALUES (1,'new')")

    @contextmanager
    def _transaction(self):
        with closing(sqlite3.connect(self.path, timeout=5)) as db:
            db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()

    def handle(self, action):
        """'stop' fences new work. The controller separately closes visible UI."""
        with self._transaction() as db:
            state = _state(db)
            if action == "stop":
                return _set(db, "stopped")
            if action == "arm" and state == "new":
                return _set(db, "armed")
            return _view(
                state, action == "status" or (action == "arm" and state == "armed")
            )

    def tick(self, start: int, end: int, quote, notify, now, *, revision=1):
        """Use a bounded, non-reentrant notify callback. Times are integer ms."""
        if type(start) is not int or type(end) is not int or not 0 <= start < end:
            raise ValueError("Expected a nonempty sale interval in milliseconds")
        if type(revision) is not int or revision not in (1, 2):
            raise ValueError("Unexpected offer revision")
        with self._transaction() as db:
            state = _state(db)
            t = _clock(now)
            if state in ("checking", "sending") and t >= end:
                return _set(db, "uncertain")
            if state != "armed" or t < start:
                return _view(state)
            if end - t < 480:
                return _set(db, "expired")
            _set(db, "checking")

        # No write lock during a private quote. Revocation can win here.
        try:
            decision = "sending" if _confirmed(quote(), revision) else "declined"
        except Exception:  # noqa: BLE001 - foreign quote may already have run
            decision = "uncertain"
        with self._transaction() as db:
            state = _state(db)
            if state != "checking":
                return _view(state)
            if decision != "sending":
                return _set(db, decision)
            _set(db, "sending")

        # Commit the claim first. Recheck consent and time under the same lock
        # held for dispatch, so no successful stop can slip between them.
        with self._transaction() as db:
            state = _state(db)
            if state != "sending":
                return _view(state)
            t = _clock(now)
            if t < start or end - t < 480:
                return _set(db, "expired")
            try:
                receipt = notify(min(800, end - t - 240))
                accepted = type(receipt) is int and receipt > 0
            except Exception:  # noqa: BLE001 - delivery outcome is unknown
                accepted = False
            return _set(db, "sent" if accepted else "uncertain")
