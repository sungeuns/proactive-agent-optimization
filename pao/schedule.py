"""Local one-shot rechecks for an already authorized individual watch."""

from typing import NamedTuple

from .core import Agent, integer, require, token

MARKETS = {"KRW-KR-all-in": "KRW", "USD-US-all-in": "USD"}


def plan(start, end, observed, stop, *, offset=0):
    """A future opening plus a nonnegative delay, before both exclusive ends."""
    if not all(integer(n, 0) for n in (start, end, observed, stop, offset)):
        return None
    due = start + offset
    return due if observed < start <= due < min(end, stop) else None


class Claim(NamedTuple):
    sid: str
    sku: str
    market: str
    minimum: int
    due: int
    deadline: int


# Share the agent's BEGIN IMMEDIATE transaction with revocation, completion
# and authorization. The scheduled permission is independent of recovery.
LIVE = """
FROM scheduled s JOIN watches w ON w.id=s.sub AND w.sku=s.sku AND w.currency=s.currency
WHERE w.state='active' AND w.expires>? AND s.state NOT IN ('used','withdrawn')
"""
PENDING = LIVE + " AND s.state='scheduled' AND s.ends>?"


class Schedule:
    """At most one local calendar read per approved individual watch."""

    def __init__(self, agent: Agent):
        self.agent = agent
        with agent.transaction() as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS scheduled(
                    sub TEXT PRIMARY KEY, sku TEXT NOT NULL, currency TEXT NOT NULL,
                    market TEXT NOT NULL, offset_s INTEGER NOT NULL,
                    revision INTEGER NOT NULL DEFAULT 0, starts INTEGER, ends INTEGER,
                    due INTEGER, state TEXT NOT NULL DEFAULT 'waiting')
            """)

    def approve(self, sid, *, approved, market, offset=0):
        """Host-only decision. An offer, a watch or recovery consent cannot grant this."""
        require(approved is True and token(sid) and integer(offset, 0))
        require(isinstance(market, str) and market in MARKETS)
        with self.agent.transaction() as db:
            now = self.agent.clock()
            require(integer(now, 0))
            added = db.execute(
                """
                INSERT OR IGNORE INTO scheduled(sub,sku,currency,market,offset_s)
                SELECT id,sku,currency,?,? FROM watches
                WHERE id=? AND state='active' AND kind IN ('price','restock')
                  AND expires>? AND currency=?
            """,
                (market, offset, sid, now, MARKETS[market]),
            )
            require(added.rowcount == 1, "unavailable or previously approved watch")

    def withdraw(self, sid):
        """Permanently withdraw only this watch's separate calendar permission."""
        require(token(sid))
        with self.agent.transaction() as db:
            db.execute(
                "UPDATE scheduled SET state='withdrawn',due=NULL WHERE sub=? AND state!='used'",
                (sid,),
            )

    def suggest(self, sid, *, sku, market, revision, start, end):
        """Record scoped public timing. Two explicit nulls cancel a suggestion."""
        if (
            not token(sid)
            or not token(sku)
            or not isinstance(market, str)
            or not integer(revision)
        ):
            return "ignored"
        with self.agent.transaction() as db:
            now = self.agent.clock()
            if not integer(now, 0):
                return "ignored"
            row = db.execute(
                "SELECT s.*,w.expires "
                + LIVE
                + " AND s.sub=? AND s.sku=? AND s.market=?",
                (now, sid, sku, market),
            ).fetchone()
            if not row or revision < row["revision"]:
                return "ignored"
            same = revision == row["revision"]
            cancel = start is None and end is None
            valid = cancel or (integer(start, 0) and integer(end, 0) and start < end)
            if same and row["state"] == "quarantined":
                return "quarantined"
            if same and valid and (start, end) == (row["starts"], row["ends"]):
                return "unchanged"
            due = None
            if same or not valid:
                state = "quarantined"
                start = end = None
            elif cancel:
                state = "cancelled"
            else:
                due = plan(start, end, now, row["expires"], offset=row["offset_s"])
                state = "scheduled" if due is not None else "outside"
            db.execute(
                """UPDATE scheduled SET revision=?, starts=?,ends=?,due=?,state=?
                          WHERE sub=?""",
                (revision, start, end, due, state, sid),
            )
            return state

    def next_due(self):
        """Return the earliest live timer, including overdue work still in its window."""
        with self.agent.transaction() as db:
            now = self.agent.clock()
            if not integer(now, 0):
                return None
            return db.execute("SELECT MIN(s.due) " + PENDING, (now, now)).fetchone()[0]

    def claim(self):
        """Spend one approved timer before returning a scope for a fresh read."""
        with self.agent.transaction() as db:
            now = self.agent.clock()
            if not integer(now, 0):
                return None
            row = db.execute(
                "SELECT s.sub,s.sku,s.market,w.version,s.due,min(w.expires,s.ends) AS deadline "
                + PENDING
                + " AND s.due<=? ORDER BY s.due,s.rowid LIMIT 1",
                (now, now, now),
            ).fetchone()
            if not row:
                return None
            last = self.agent.clock()
            if not integer(last, 0) or not now <= last < row["deadline"]:
                return None
            db.execute(
                "UPDATE scheduled SET state='used', due=NULL WHERE sub=?", (row["sub"],)
            )
            # The earliest timer may have changed since next_due(). Consumers
            # need this claim's own bounds to reject an older cached response.
            return Claim(*row)
