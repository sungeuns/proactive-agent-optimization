"""Durable one-campaign dry run. The host verifies source, clock and consent."""

from .lantern_chime import Notice, due, parse, replace
from .lantern_forecast import need, number, valid_sku


class Inbox:
    """No network, price claim, notification, or OS calendar write."""

    def __init__(self, db, source, uid):
        valid_sku(source)
        self.db = db
        self.binding = (source, uid)
        self.state()

    @classmethod
    def enroll(cls, db, source, uid, now, until, *, allowed):
        valid_sku(source)
        need(allowed is True and number(now) < number(until) and not db.in_transaction)
        # Validate the UID even for an empty register.
        Notice(uid, 0, now // 1000 * 1000, now // 1000 * 1000)
        db.execute("BEGIN IMMEDIATE")
        try:
            db.execute("""CREATE TABLE chime (
                source TEXT, uid TEXT, cutoff INTEGER, clock INTEGER,
                seq INTEGER, modified INTEGER, check_ms INTEGER, cancelled INTEGER, state TEXT)""")
            db.execute(
                "INSERT INTO chime VALUES (?,?,?,?,-1,NULL,NULL,0,'empty')",
                (source, uid, until, now),
            )
            db.execute("COMMIT")
        except BaseException:
            db.execute("ROLLBACK")
            raise
        return cls(db, source, uid)

    def state(self):
        row = self.db.execute(
            "SELECT cutoff,clock,seq,modified,check_ms,cancelled,state FROM chime WHERE source=? AND uid=?",
            self.binding,
        ).fetchone()
        need(row is not None)
        return dict(
            zip(
                (
                    "cutoff",
                    "clock",
                    "seq",
                    "modified",
                    "check_ms",
                    "cancelled",
                    "state",
                ),
                row,
                strict=True,
            )
        )

    def observe(self, now, *, allowed, raw=None, source=None, fmt="ical"):
        """One verified input or just a clock tick. Calling this never claims a read."""
        db = self.db
        need(not db.in_transaction)
        db.execute("BEGIN IMMEDIATE")
        try:
            s = self.state()
            if allowed is not True:
                s["state"] = "revoked"
            elif s["state"] not in ("revoked", "expired"):
                need(number(now) >= s["clock"])
                s["clock"] = now
                if now >= s["cutoff"]:
                    s["state"] = "expired"
                elif raw is not None:
                    need(source == self.binding[0])
                    item = parse(raw, self.binding[1], fmt)
                    need(
                        item.stamp <= now
                        and (item.cancelled or item.stamp < item.check)
                    )
                    if item.seq >= s["seq"]:
                        old = (
                            None
                            if s["seq"] == -1
                            else Notice(
                                self.binding[1],
                                s["seq"],
                                s["modified"],
                                s["check_ms"],
                                bool(s["cancelled"]),
                            )
                        )
                        if item.seq == s["seq"] and item != old:
                            s["state"] = "conflict"
                        elif item.seq > s["seq"]:
                            replace(old, item, now=now, allowed=True)
                            s.update(
                                seq=item.seq,
                                modified=item.stamp,
                                check_ms=item.check,
                                cancelled=int(item.cancelled),
                                state="cancelled" if item.cancelled else "scheduled",
                            )
            db.execute(
                """UPDATE chime SET clock=:clock,seq=:seq,modified=:modified,
                      check_ms=:check_ms,cancelled=:cancelled,state=:state""",
                s,
            )
            target = None
            if s["state"] == "scheduled":
                msg = Notice(self.binding[1], s["seq"], s["modified"], s["check_ms"])
                target = due(msg, now, s["cutoff"], allowed=allowed)
            db.execute("COMMIT")
        except BaseException:
            db.execute("ROLLBACK")
            raise
        return {
            "state": s["state"],
            "seq": s["seq"],
            "candidate_ms": target,
            "execute": False,
            "notify": False,
        }
