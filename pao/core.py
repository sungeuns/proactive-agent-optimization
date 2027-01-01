"""Two durable stores. Network I/O stays outside transactions."""

import base64
import hashlib
import json
import re
import secrets
import sqlite3
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
from threading import Lock
from typing import NamedTuple

EVENT = "offer.changed"
MERCHANT = "demo"
MAX_AGE = 300
LEASE = 7 * 24 * 3600
MAX_ATTEMPTS = 4
TOKEN = re.compile(r"[A-Za-z0-9_.-]{1,64}")
LIMIT = 2**53 - 1


def require(ok, reason="invalid input"):
    if not ok:
        raise ValueError(reason)


def integer(x, low=1):
    return type(x) is int and low <= x <= LIMIT


def token(x):
    return isinstance(x, str) and bool(TOKEN.fullmatch(x))


def encode(obj):
    return json.dumps(
        obj, separators=(",", ":"), sort_keys=True, allow_nan=False
    ).encode()


def iso(t):
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def identifier(grant, sku, callback):
    # This lab authenticates exactly one agent principal.
    key = encode(["lab-agent", callback, EVENT, {"grant": grant, "sku": sku}])
    return "sub_" + hashlib.sha256(key).hexdigest()[:32]


def signing_key(secret):
    require(isinstance(secret, str) and secret.startswith("whsec_"))
    key = base64.b64decode(secret[6:], validate=True)
    require(24 <= len(key) <= 64)
    return key


def check_offer(offer):
    require(
        type(offer) is dict
        and set(offer)
        == {"merchant", "sku", "version", "currency", "total", "stock", "valid_until"}
    )
    require(
        offer["merchant"] == MERCHANT
        and token(offer["sku"])
        and offer["sku"] not in (".", "..")
    )
    require(
        type(offer["currency"]) is str and re.fullmatch("[A-Z]{3}", offer["currency"])
    )
    require(type(offer["stock"]) is bool)
    require(all(integer(offer[k]) for k in ("total", "valid_until", "version")))
    return offer


def check_event(event, now):
    require(
        type(event) is dict and set(event) == {"eventId", "name", "timestamp", "data"}
    )
    require(
        event["name"] == EVENT
        and token(event["eventId"])
        and event["eventId"] not in (".", "..")
    )
    stamp = event["timestamp"]
    # strptime by itself accepts lowercase separators and non-ASCII digits.
    require(
        isinstance(stamp, str)
        and re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", stamp
        )
    )
    occurred = int(
        datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ")
        .replace(tzinfo=timezone.utc)
        .timestamp()
    )
    require(0 <= now - occurred < MAX_AGE, "expired event")
    data = event["data"]
    require(type(data) is dict and set(data) == {"merchant", "sku", "version"})
    require(
        data["merchant"] == MERCHANT
        and token(data["sku"])
        and data["sku"] not in (".", "..")
        and integer(data["version"])
    )
    return data


class Database:
    def __init__(self, path, clock):
        self.path, self.clock = path, clock
        with self.transaction() as db:
            db.executescript(self.schema)

    @contextmanager
    def transaction(self):
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        try:
            with db:
                db.execute("BEGIN IMMEDIATE")
                yield db
        finally:
            db.close()


class Merchant(Database):
    schema = """
    CREATE TABLE IF NOT EXISTS offers(sku TEXT PRIMARY KEY, snapshot TEXT);
    CREATE TABLE IF NOT EXISTS subscriptions(
        id TEXT PRIMARY KEY, sku TEXT, secret TEXT, expires INTEGER, live INTEGER);
    CREATE TABLE IF NOT EXISTS grant_caps(sub TEXT PRIMARY KEY, until_s INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS outbox(
        event_id TEXT PRIMARY KEY, sub TEXT, body TEXT, created INTEGER,
        due INTEGER, attempts INTEGER DEFAULT 0, state TEXT DEFAULT 'pending');
    CREATE INDEX IF NOT EXISTS due_events ON outbox(state, due);
    """

    def __init__(self, path, clock):
        super().__init__(path, clock)
        self._guard = Lock()
        self._registering = Counter()
        self._cancelled = set()

    @contextmanager
    def registering(self, sid):
        # The challenge crosses an HTTP boundary. Only keep cancellation
        # markers while requests for this exact identity are in flight.
        with self._guard:
            self._registering[sid] += 1
        try:
            yield
        finally:
            with self._guard:
                self._registering[sid] -= 1
                if not self._registering[sid]:
                    del self._registering[sid]
                    self._cancelled.discard(sid)

    def register(self, sid, sku, secret, ttl=LEASE, deadline=None, cap=None):
        signing_key(secret)
        with self.transaction() as db:
            with self._guard:
                require(sid not in self._cancelled, "cancelled during registration")
            row = db.execute(
                "SELECT * FROM subscriptions WHERE id=?", (sid,)
            ).fetchone()
            require(
                not row
                or (
                    row["live"]
                    and row["secret"] == secret
                    and row["sku"] == sku
                    and self.clock() < row["expires"]
                ),
                "expired or incompatible grant",
            )
            now = self.clock()
            require(integer(ttl) and ttl <= LEASE)
            require(deadline is None or integer(deadline))
            expires = now + ttl if deadline is None else min(now + ttl, deadline)
            # A retry may omit metadata or use an older, longer permission.
            # A relative lease can renew but cannot erase the owner's cap.
            if cap is not None:
                require(integer(cap))
                db.execute(
                    """INSERT INTO grant_caps VALUES(?,?)
                       ON CONFLICT(sub) DO UPDATE SET until_s=min(grant_caps.until_s,excluded.until_s)""",
                    (sid, cap),
                )
            bound = db.execute(
                "SELECT until_s FROM grant_caps WHERE sub=?", (sid,)
            ).fetchone()
            if bound:
                expires = min(expires, bound[0])
            require(now < expires, "expired during registration")
            db.execute(
                """INSERT INTO subscriptions VALUES(?,?,?,?,1)
                          ON CONFLICT(id) DO UPDATE SET expires=excluded.expires""",
                (sid, sku, secret, expires),
            )
            return {
                "id": sid,
                "refreshBefore": iso(expires),
                "cursor": None,
                "truncated": False,
            }

    def cancel(self, sid):
        with self.transaction() as db:
            with self._guard:
                if sid in self._registering:
                    self._cancelled.add(sid)
            db.execute("UPDATE subscriptions SET live=0,secret=NULL WHERE id=?", (sid,))
            db.execute(
                "UPDATE outbox SET state='cancelled' WHERE sub=? AND state='pending'",
                (sid,),
            )

    def read(self, sku):
        with self.transaction() as db:
            row = db.execute(
                "SELECT snapshot FROM offers WHERE sku=?", (sku,)
            ).fetchone()
            if not row:
                raise KeyError("unknown sku")
            return json.loads(row[0])

    def revisions(self, skus):
        """Read one coherent regional ledger, including withdrawn offers."""
        with self.transaction() as db:
            return [
                json.loads(row[0])
                for row in db.execute(
                    "SELECT snapshot FROM offers WHERE sku IN ("
                    + ",".join("?" for _ in skus)
                    + ")",
                    skus,
                )
            ]

    def change(self, offer):
        check_offer(offer)
        sku, version = offer["sku"], offer["version"]
        with self.transaction() as db:
            now = self.clock()
            row = db.execute(
                "SELECT snapshot FROM offers WHERE sku=?", (sku,)
            ).fetchone()
            if row:
                previous = json.loads(row[0])
                if offer == previous:
                    return 0
                require(version > previous["version"], "version conflict")
            db.execute(
                "INSERT OR REPLACE INTO offers VALUES(?,?)",
                (sku, encode(offer).decode()),
            )
            subs = db.execute(
                "SELECT id FROM subscriptions WHERE sku=? AND live=1 AND expires>?",
                (sku, now),
            ).fetchall()
            for sub in subs:
                eid = "evt_" + secrets.token_hex(16)
                hint = {
                    "eventId": eid,
                    "name": EVENT,
                    "timestamp": iso(now),
                    "data": {"merchant": MERCHANT, "sku": sku, "version": version},
                }
                db.execute(
                    "INSERT INTO outbox(event_id,sub,body,created,due) VALUES(?,?,?,?,?)",
                    (eid, sub[0], encode(hint).decode(), now, now),
                )
            return len(subs)

    def ready(self):
        with self.transaction() as db:
            now = self.clock()
            db.execute(
                "UPDATE subscriptions SET live=0,secret=NULL WHERE expires<=?", (now,)
            )
            db.execute(
                """UPDATE outbox SET state='expired' WHERE state='pending' AND
                          (created<=? OR sub IN (SELECT id FROM subscriptions WHERE live=0))""",
                (now - MAX_AGE,),
            )
            return [
                dict(row)
                for row in db.execute(
                    """
                SELECT o.*,s.secret FROM outbox o JOIN subscriptions s ON s.id=o.sub
                WHERE o.state='pending' AND o.due<=? AND s.live=1 ORDER BY o.rowid""",
                    (now,),
                )
            ]

    def for_dispatch(self, event_id):
        """Recheck one queued event immediately before signing it, outside network I/O."""
        with self.transaction() as db:
            now = self.clock()
            row = db.execute(
                """SELECT o.*, s.live, s.expires, s.secret
                   FROM outbox o JOIN subscriptions s ON s.id=o.sub
                   WHERE o.event_id=? AND o.state='pending' AND o.due<=?""",
                (event_id, now),
            ).fetchone()
            if row is None:
                return None
            if (
                row["live"]
                and now < row["expires"]
                and 0 <= now - row["created"] < MAX_AGE
            ):
                return dict(row)
            db.execute(
                "UPDATE outbox SET state='expired' WHERE event_id=?", (event_id,)
            )
            db.execute(
                "UPDATE subscriptions SET live=0,secret=NULL WHERE id=? AND expires<=?",
                (row["sub"], now),
            )
            return None

    def finish_attempt(self, item, status):
        retry = status in (0, 408, 429) or status >= 500
        attempts = item["attempts"] + 1
        state = (
            "accepted"
            if 200 <= status < 300
            else ("pending" if retry and attempts < MAX_ATTEMPTS else "failed")
        )
        with self.transaction() as db:
            db.execute(
                """UPDATE outbox SET attempts=?, due=?, state=?
                          WHERE event_id=? AND state='pending' AND attempts=?""",
                (
                    attempts,
                    self.clock() + 2 ** (attempts - 1),
                    state,
                    item["event_id"],
                    item["attempts"],
                ),
            )

    def next_due(self):
        with self.transaction() as db:
            return db.execute(
                "SELECT MIN(due) FROM outbox WHERE state='pending'"
            ).fetchone()[0]


class Grant(NamedTuple):
    """Local authorization for one member of a fixed public-offer cohort."""

    ceiling: int
    approved: bool
    kind: str = "price"


class Agent(Database):
    schema = """
    CREATE TABLE IF NOT EXISTS endpoint(singleton INTEGER PRIMARY KEY, port INTEGER);
    CREATE TABLE IF NOT EXISTS watches(
        id TEXT PRIMARY KEY, grant_id TEXT UNIQUE, secret TEXT, sku TEXT,
        currency TEXT, ceiling INTEGER, kind TEXT, expires INTEGER,
        version INTEGER, state TEXT);
    CREATE TABLE IF NOT EXISTS announced(sub TEXT PRIMARY KEY, version INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS observed(sub TEXT, eid TEXT, PRIMARY KEY(sub,eid));
    CREATE TABLE IF NOT EXISTS inbox(
        sub TEXT PRIMARY KEY, received INTEGER, evidence TEXT);
    CREATE TABLE IF NOT EXISTS members(
        id TEXT PRIMARY KEY, topic TEXT NOT NULL, ceiling INTEGER NOT NULL,
        kind TEXT NOT NULL, state TEXT NOT NULL);
    CREATE INDEX IF NOT EXISTS by_topic ON members(topic,state,ceiling);
    CREATE TABLE IF NOT EXISTS recovery(sub TEXT PRIMARY KEY, spent INTEGER NOT NULL);
    """

    def propose(self, offer, callback, *, approved, ceiling, kind, expires):
        request = Grant(ceiling, approved, kind)
        sid, _ = self._create(offer, callback, expires, (request,), grouped=False)
        return sid

    def propose_group(self, offer, callback, expires, requests):
        return self._create(offer, callback, expires, tuple(requests), grouped=True)

    def _create(self, offer, callback, expires, requests, *, grouped):
        check_offer(offer)
        require(integer(expires) and self.clock() < expires <= self.clock() + LEASE)
        require(offer["valid_until"] > self.clock(), "stale baseline")
        require(1 <= len(requests) <= 1000)
        for request in requests:
            require(
                isinstance(request, Grant) and request.approved is True,
                "explicit grant required",
            )
            require(request.kind in ("price", "restock") and integer(request.ceiling))
            if request.kind == "restock":
                require(not offer["stock"], "restock needs an unavailable baseline")
            else:
                require(offer["total"] > request.ceiling, "price already qualifies")
        grant = secrets.token_hex(16)
        secret = "whsec_" + base64.b64encode(secrets.token_bytes(32)).decode()
        sid = identifier(grant, offer["sku"], callback)
        members = []
        with self.transaction() as db:
            db.execute(
                "INSERT INTO watches VALUES(?,?,?,?,?,?,?,?,?,'pending')",
                (
                    sid,
                    grant,
                    secret,
                    offer["sku"],
                    offer["currency"],
                    0 if grouped else requests[0].ceiling,
                    "group" if grouped else requests[0].kind,
                    expires,
                    offer["version"],
                ),
            )
            if grouped:
                for request in requests:
                    member = "local_" + secrets.token_hex(16)
                    db.execute(
                        "INSERT INTO members VALUES(?,?,?,?,'open')",
                        (member, sid, request.ceiling, request.kind),
                    )
                    members.append(member)
        return sid, members

    def watch(self, sid):
        with self.transaction() as db:
            row = db.execute("SELECT * FROM watches WHERE id=?", (sid,)).fetchone()
            if not row:
                raise KeyError("unknown subscription")
            return dict(row)

    def revoke(self, sid):
        with self.transaction() as db:
            db.execute(
                """UPDATE watches SET state='revoked' WHERE id=?
                          AND state IN ('pending','active')""",
                (sid,),
            )
            db.execute(
                "UPDATE members SET state='revoked' WHERE topic=? AND state='open'",
                (sid,),
            )

    def pending_groups(self):
        with self.transaction() as db:
            return [
                r[0]
                for r in db.execute(
                    "SELECT id FROM watches WHERE kind='group' AND state='pending'"
                )
            ]

    def withdraw(self, member):
        """Return a subscription for remote cleanup only when nobody still needs it."""
        with self.transaction() as db:
            row = db.execute(
                "SELECT topic FROM members WHERE id=?", (member,)
            ).fetchone()
            require(row is not None, "unknown member")
            sid = row[0]
            db.execute(
                "UPDATE members SET state='revoked' WHERE id=? AND state='open'",
                (member,),
            )
            if db.execute(
                "SELECT 1 FROM members WHERE topic=? AND state='open'", (sid,)
            ).fetchone():
                return None
            db.execute(
                "UPDATE watches SET state='revoked' WHERE id=? AND state IN ('pending','active')",
                (sid,),
            )
            return sid

    def approve_recovery(self, sid, *, approved):
        """Allow at most one additional read for this grant's lifetime."""
        require(approved is True, "separate approval required")
        with self.transaction() as db:
            added = db.execute(
                """INSERT OR IGNORE INTO recovery(sub,spent)
                   SELECT id,0 FROM watches WHERE id=? AND state='active'
                   AND kind IN ('price','restock') AND expires>?""",
                (sid, self.clock()),
            )
            require(added.rowcount == 1, "unavailable or previously approved grant")

    def cancel_recovery(self, sid):
        """Disarm the extra read without ending the event subscription."""
        with self.transaction() as db:
            db.execute("UPDATE recovery SET spent=1 WHERE sub=?", (sid,))

    def claim_recovery(self, limit):
        require(integer(limit))
        with self.transaction() as db:
            rows = db.execute(
                """SELECT w.id,w.sku,w.version FROM recovery r JOIN watches w ON w.id=r.sub
                   WHERE r.spent=0 AND w.state='active' AND w.expires>?
                   ORDER BY r.rowid LIMIT ?""",
                (self.clock(), limit + 1),
            ).fetchall()
            claimed = rows[:limit]
            db.executemany(
                "UPDATE recovery SET spent=1 WHERE sub=?", [(r["id"],) for r in claimed]
            )
            return claimed, len(rows) > limit

    def note_change(self, sid, version):
        """Remember scoped, authenticated hints even if the reader is behind."""
        require(integer(version))
        with self.transaction() as db:
            db.execute(
                """INSERT INTO announced(sub, version)
                   SELECT id, ? FROM watches
                   WHERE id=? AND state IN ('pending','active') AND expires>? AND version<?
                   ON CONFLICT(sub) DO UPDATE SET version=max(announced.version,excluded.version)""",
                (version, sid, self.clock(), version),
            )

    def seen(self, sid, eid):
        with self.transaction() as db:
            return bool(
                db.execute(
                    "SELECT 1 FROM observed WHERE sub=? AND eid=?", (sid, eid)
                ).fetchone()
            )

    def decide(self, sid, snapshot, minimum, event_id, *, activate=False):
        check_offer(snapshot)
        with self.transaction() as db:
            w = db.execute("SELECT * FROM watches WHERE id=?", (sid,)).fetchone()
            now = self.clock()
            require(w and w["sku"] == snapshot["sku"], "scope mismatch")
            if activate:
                require(w["state"] == "pending" and now < w["expires"], "grant lost")
                require(snapshot["version"] >= minimum, "stale setup")
                db.execute("UPDATE watches SET state='active' WHERE id=?", (sid,))
            elif w["state"] != "active" or now >= w["expires"]:
                return "inactive"
            # Check inside the same transaction as inbox commit. A higher
            # authenticated hint may have arrived during this read or a restart.
            latest = db.execute(
                "SELECT version FROM announced WHERE sub=?", (sid,)
            ).fetchone()
            if latest:
                minimum = max(minimum, latest[0])
            version = snapshot["version"]
            if version < minimum:
                require(not activate, "announced revision unavailable during setup")
                return "behind"
            if version <= w["version"]:
                return "duplicate"
            if not db.execute(
                "INSERT OR IGNORE INTO observed VALUES(?,?)", (sid, event_id)
            ).rowcount:
                return "duplicate"
            db.execute("UPDATE watches SET version=? WHERE id=?", (version, sid))
            if (
                not snapshot["stock"]
                or snapshot["currency"] != w["currency"]
                or now >= snapshot["valid_until"]
            ):
                return "ineligible"
            # A topic carries no permission of its own. Its members, cursor and
            # inbox entries share the same transaction and the same public quote.
            grouped = w["kind"] == "group"
            if grouped:
                matches = db.execute(
                    """SELECT id,kind FROM members
                       WHERE topic=? AND state='open' AND ceiling>=?""",
                    (sid, snapshot["total"]),
                ).fetchall()
            else:
                matches = [w] if snapshot["total"] <= w["ceiling"] else []
            if not matches:
                return "ineligible"
            for recipient in matches:
                evidence = dict(snapshot, event_id=event_id, kind=recipient["kind"])
                db.execute(
                    "INSERT INTO inbox VALUES(?,?,?)",
                    (recipient["id"], now, encode(evidence).decode()),
                )
                if grouped:
                    db.execute(
                        "UPDATE members SET state='complete' WHERE id=?",
                        (recipient["id"],),
                    )
            if (
                not grouped
                or not db.execute(
                    "SELECT 1 FROM members WHERE topic=? AND state='open'", (sid,)
                ).fetchone()
            ):
                db.execute("UPDATE watches SET state='complete' WHERE id=?", (sid,))
            if self.clock() >= min(w["expires"], snapshot["valid_until"]):
                # Even a single receipt can cross a deadline during serialization.
                # Roll back the inbox writes and the event cursor together.
                db.rollback()
                require(not activate, "expired during setup")
                return "inactive"
            return "recorded"

    def receipts(self):
        with self.transaction() as db:
            return [
                dict(json.loads(r["evidence"]), received=r["received"], sub=r["sub"])
                for r in db.execute("SELECT * FROM inbox ORDER BY rowid")
            ]
