"""One trusted host binding per SQLite database. No actions or notifications."""

from contextlib import contextmanager

from .lantern_forecast import need, number, valid_sku
from .lantern_knock import interrupt, timer

_FIELDS = ("epoch", "last", "due", "previous", "used", "cart", "stage")


@contextmanager
def _write(db):
    # A claim must commit before the caller can start a check.
    need(not db.in_transaction)
    db.execute("BEGIN IMMEDIATE")
    try:
        yield
        db.execute("COMMIT")
    except BaseException:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise


class Watch:
    """The host authenticates the source and supplies fresh permission and time.

    Use one dedicated connection per worker. No automatic recovery of an
    unfinished check. Only its original in-process ticket can finish it.
    """

    @classmethod
    def enroll(cls, db, shop, grant, sku, epoch, hint, *, allowed):
        need(allowed is True)
        for value in (shop, grant, sku):
            valid_sku(value)
        due = timer("both", epoch, epoch, hint, 0, allowed=allowed)
        with _write(db):
            db.execute("""CREATE TABLE IF NOT EXISTS watch(
                slot INTEGER PRIMARY KEY CHECK(slot=1), shop TEXT, binding TEXT,
                sku TEXT, epoch INTEGER, last INTEGER, due INTEGER,
                previous INTEGER, used INTEGER, cart INTEGER, stage TEXT)""")
            need(db.execute("SELECT 1 FROM watch").fetchone() is None)
            db.execute(
                "INSERT INTO watch VALUES (1,?,?,?,?,?,?,0,0,0,'waiting')",
                (shop, grant, sku, epoch, epoch, due),
            )
        return cls(db, shop, grant, sku)

    def __init__(self, db, shop, grant, sku):
        self._db = db
        self._key = (shop, grant, sku)
        for value in self._key:
            valid_sku(value)
        self._ticket = None
        self.state()

    def state(self):
        row = self._db.execute(
            "SELECT epoch,last,due,previous,used,cart,stage FROM watch "
            "WHERE slot=1 AND shop=? AND binding=? AND sku=?",
            self._key,
        ).fetchone()
        need(row is not None)
        return dict(zip(_FIELDS, row, strict=True))

    @contextmanager
    def _change(self, now, allowed):
        with _write(self._db):
            s = self.state()
            if allowed is not True:
                s.update(stage="revoked", due=None)
            elif s["stage"] in ("waiting", "checking"):
                need(number(now) >= s["last"])
                s["last"] = now
                if now >= s["epoch"] + 14000:
                    s.update(stage="expired", due=None)
            yield s
            self._db.execute(
                "UPDATE watch SET last=:last,due=:due,previous=:previous,"
                "used=:used,cart=:cart,stage=:stage WHERE slot=1",
                s,
            )

    def revoke(self):
        with self._change(None, False):
            pass

    def signal(self, shop, topic, event, now, *, allowed):
        """Return whether a new sequence was accepted, even if already due."""
        with self._change(now, allowed) as s:
            if shop != self._key[0] or s["stage"] != "waiting":
                return False
            before = s["previous"]
            s["due"], s["previous"] = interrupt(
                "both",
                self._key[2],
                s["epoch"],
                s["due"],
                s["used"],
                before,
                now,
                topic,
                event,
                allowed=allowed,
            )
            return s["previous"] != before

    def claim(self, now, *, allowed):
        """Spend a public check before returning a local, single-use ticket."""
        with self._change(now, allowed) as s:
            if s["stage"] != "waiting" or now < s["due"] or s["used"] >= 2:
                return None
            s.update(stage="checking", due=None, used=s["used"] + 1)
        self._ticket = object()
        return self._ticket

    def finish(self, ticket, now, hint=None, *, candidate=False, allowed):
        """Record a simulated observation. A candidate reserves the one cart slot.

        A True result only acknowledges the transition. The host still needs
        fresh cart and grant checks before any action.
        """
        with self._change(now, allowed) as s:
            if s["stage"] != "checking" or ticket is None or ticket is not self._ticket:
                return False
            need(type(candidate) is bool)
            if candidate:
                need(s["cart"] == 0)
                s.update(stage="reserved", cart=1)
            else:
                due = timer("both", s["epoch"], now, hint, s["used"], allowed=allowed)
                s.update(stage="waiting" if due is not None else "closed", due=due)
        self._ticket = None
        return True
