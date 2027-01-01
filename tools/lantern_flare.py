"""Local research scheduler for one enrolled offer. A signal can only request a fresh check."""

from dataclasses import dataclass

PATHS = ("poll", "queue", "queue_check", "edge", "edge_check")


@dataclass(frozen=True)
class Tick:
    # One host-owned, authenticated feed per approved offer. No remote payload is trusted for eligibility.
    step: int
    queued: bool = False
    expanded: bool = False
    permitted: bool = True


def due(path, event):
    if type(event) is not Tick or type(path) is not str or path not in PATHS:
        raise ValueError("Unknown policy")
    if (
        type(event.step) is not int
        or not 1 <= event.step <= 5
        or any(
            type(v) is not bool for v in (event.queued, event.expanded, event.permitted)
        )
    ):
        raise ValueError("Malformed local tick")
    if not event.permitted:
        return False
    if path == "poll":
        return event.step in (1, 3, 5)
    if path.endswith("_check") and event.step == 3:
        return True
    return event.queued if path.startswith("queue") else event.expanded


def claim(db, path, event):
    """Reserve one local wake before I/O. A closed or revoked watch stays closed."""
    wake = due(path, event)
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "CREATE TABLE IF NOT EXISTS flare(id INTEGER PRIMARY KEY CHECK(id=1),path TEXT,last INTEGER,closed INTEGER)"
        )
        db.execute("INSERT OR IGNORE INTO flare VALUES(1,?,0,0)", (path,))
        policy, last, closed = db.execute(
            "SELECT path,last,closed FROM flare WHERE id=1"
        ).fetchone()
        if policy != path:
            raise ValueError("Changed policy")
        if not event.permitted:
            db.execute("UPDATE flare SET closed=1 WHERE id=1")
            return False
        if closed or event.step <= last:
            return False
        db.execute("UPDATE flare SET last=? WHERE id=1", (event.step,))
        return wake


def stop(db):
    with db:
        db.execute("UPDATE flare SET closed=1 WHERE id=1")
