"""Durable wake hints for one local watch per SQLite file. No I/O to the merchant."""

from contextlib import contextmanager

PATHS = ("ram", "sync", "manual", "repair", "audit")


def _number(n):
    if type(n) is not int or not 0 < n < 2**63:
        raise ValueError("Expected a positive SQLite revision")
    return n


class Inbox:
    """Single checking worker. Receipt is independent of checking and display."""

    def __init__(self, db, path):
        if type(path) is not str or path not in PATHS:
            raise ValueError("Unknown receiver")
        self.db = db
        self.path = path
        with self._write():
            db.execute(
                "CREATE TABLE IF NOT EXISTS persist("
                "id INTEGER PRIMARY KEY CHECK(id=1), policy TEXT NOT NULL,"
                "rev INTEGER NOT NULL, checked INTEGER NOT NULL, closed INTEGER NOT NULL)"
            )
            db.execute("INSERT OR IGNORE INTO persist VALUES(1,?,0,0,0)", (path,))
            if db.execute("SELECT policy FROM persist").fetchone() != (path,):
                raise ValueError("Policy mismatch")

    @contextmanager
    def _write(self):
        if self.db.in_transaction:
            raise ValueError("Use a dedicated connection")
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
            self.db.execute("COMMIT")
        except BaseException:
            if self.db.in_transaction:
                self.db.execute("ROLLBACK")
            raise

    def receive(self, revision):
        """Accept an authenticated, host-bound revision. ACK only after return."""
        with self._write():
            n = _number(revision)
            updated = self.db.execute(
                "UPDATE persist SET rev=? WHERE rev<? AND closed=0", (n, n)
            ).rowcount
        return bool(updated)

    def pending(self, *, resumed=False, session=False, permitted):
        """None means idle, 0 means a fresh check without a queued revision."""
        if any(type(x) is not bool for x in (resumed, session, permitted)):
            raise ValueError("Invalid local state")
        if not permitted:
            self.close()
            return None
        rev, checked, closed = self.db.execute(
            "SELECT rev,checked,closed FROM persist"
        ).fetchone()
        if closed:
            return None
        if rev > checked:
            return rev
        if resumed and (
            self.path == "audit" or (self.path == "repair" and not session)
        ):
            return 0
        return None

    def checked(self, revision):
        """Mark only the revision covered by a completed fresh read."""
        with self._write():
            n = _number(revision)
            if not self.db.execute(
                "UPDATE persist SET checked=max(checked,?) WHERE rev>=?", (n, n)
            ).rowcount:
                raise ValueError("Unknown revision")

    def close(self):
        with self._write():
            self.db.execute("UPDATE persist SET closed=1,rev=0,checked=0")
