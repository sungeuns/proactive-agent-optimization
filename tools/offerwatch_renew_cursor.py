"""Isolated SQLite study of witnessed price changes. Only a private local test inbox.

One trusted process at a time. The host authenticates and orders seller revisions,
owns a fresh private folder per watch, supplies a common logical clock, and fences
previous writers before a readback. No network, cart or notification functions.
"""

import json
import os
import re
import sqlite3
import stat
import uuid
from contextlib import closing, contextmanager
from pathlib import Path

AGENT = "agent.db"
INBOX = "inbox.db"
POLICIES = ("page", "once", "witness")
MAX_MS = 4_102_444_800_000


def need(ok):
    if not ok:
        raise ValueError("hold")


def positive(x, cap=MAX_MS):
    return type(x) is int and 0 < x <= cap


def pack(x):
    return json.dumps(x, separators=(",", ":"), sort_keys=True, allow_nan=False)


def code(x):
    return type(x) is str and re.fullmatch("[A-Za-z0-9_.-]{1,64}", x)


def private(folder):
    info = folder.lstat()
    need(stat.S_ISDIR(info.st_mode) and info.st_mode & 0o077 == 0)
    need(info.st_uid == os.getuid())


@contextmanager
def opened(folder, name, write=False):
    private(folder)
    path = folder / name
    info = path.lstat()
    need(stat.S_ISREG(info.st_mode) and info.st_mode & 0o077 == 0)
    need(info.st_uid == os.getuid() and info.st_nlink == 1)
    with closing(
        sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, isolation_level=None)
    ) as db:
        db.execute("PRAGMA synchronous=FULL")
        need(db.execute("PRAGMA journal_mode").fetchone()[0] == "delete")
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield db
        db.commit()


def create(folder, scope, watches, since, policy="witness"):
    folder = Path(folder).absolute()
    private(folder)
    need(code(scope) and positive(since) and policy in POLICIES)
    need(type(watches) is list and 1 <= len(watches) <= 100 and all(map(code, watches)))
    need(len(set(watches)) == len(watches))
    uid = uuid.uuid4().hex
    initial = {
        "id": uid,
        "scope": scope,
        "policy": policy,
        "since": since,
        "watches": sorted(watches),
        "time": since,
        "active": True,
        "rev": 0,
        "end": 0,
        "base": None,
        "patch": None,
        "known": {},
        "used": {},
        "intent": None,
        "closed": False,
        "conflict": False,
    }
    for name in (AGENT, INBOX):
        os.close(os.open(folder / name, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600))
        with opened(folder, name, True) as db:
            if name == AGENT:
                db.execute(
                    "CREATE TABLE agent(k INTEGER PRIMARY KEY CHECK(k=1), body TEXT NOT NULL)"
                )
                db.execute("INSERT INTO agent VALUES(1,?)", (pack(initial),))
            else:
                db.execute("CREATE TABLE owner(id TEXT NOT NULL)")
                db.execute("INSERT INTO owner VALUES(?)", (uid,))
                db.execute(
                    "CREATE TABLE received(rev INTEGER PRIMARY KEY, at_ms INTEGER NOT NULL, body TEXT NOT NULL)"
                )
    return Cursor(folder, scope)


def validate(packet):
    need(type(packet) is list and len(packet) in (4, 5))
    kind, rev, end = packet[:3]
    need(positive(rev) and positive(end) and rev < end)
    base = kind == "obs1"
    need((base and len(packet) == 5) or (kind == "amend1" and len(packet) == 4))
    rows = packet[-1]
    need(type(rows) is list and 1 <= len(rows) <= 100)
    names = set()
    for row in rows:
        need(type(row) is list and len(row) == (5 if base else 3))
        sku = row[0]
        need(code(sku) and sku not in names)
        names.add(sku)
        if base:
            need(
                positive(row[1], 99_999_999_999) and positive(row[2]) and row[2] >= end
            )
        stamp, amount = row[-2:]
        need(type(stamp) is int and type(amount) is int)
        need(
            stamp == amount == 0
            or (positive(stamp, rev) and positive(amount, 99_999_999_999))
        )
    if base:
        need(type(packet[3]) is list)
        for sku in packet[3]:
            need(code(sku) and sku in names)
            names.remove(sku)
    return "base" if base else "patch"


def advances(old, pair):
    return pair == old or pair[0] > old[0]


def effective(state):
    """Materialize only confirmed rows. A patch cannot assert prices by itself."""
    base, patch = state["base"], state["patch"]
    if base is None:
        return {}
    edits = {}
    if patch is not None:
        need([row[0] for row in patch[-1]] == base[3])
        edits = {row[0]: row[1:] for row in patch[-1]}
    ready = {}
    for sku, unit, _, stamp, regular in base[-1]:
        if sku in base[3] and sku not in edits:
            continue
        old = [stamp, regular]
        pair = edits.get(sku, old)
        need(advances(old, pair) and advances(state["known"].get(sku, [0, 0]), pair))
        ready[sku] = [unit, *pair]
    return ready


def pick(state):
    out = []
    for sku, (unit, stamp, regular) in effective(state).items():
        if sku not in state["watches"] or stamp <= state["since"] or unit >= regular:
            continue
        seen = state["used"].get(sku)
        if seen and (
            state["policy"] == "once"
            or (state["policy"] == "witness" and stamp <= seen)
        ):
            continue
        out.append([unit, sku, stamp, regular])
    return sorted(out)[:5]


def state_of(db, scope):
    (raw,) = db.execute("SELECT body FROM agent WHERE k=1").fetchone()
    state = json.loads(raw)
    need(state["scope"] == scope)
    return state


def owner(db, state):
    need(db.execute("SELECT id FROM owner").fetchall() == [(state["id"],)])


class Cursor:
    def __init__(self, folder, scope, hook=None):
        self.folder = Path(folder).absolute()
        self.scope = scope
        self.hook = hook or (lambda _point: None)

    def inspect(self):
        with opened(self.folder, AGENT) as db:
            return state_of(db, self.scope)

    def receipts(self):
        state = self.inspect()
        with opened(self.folder, INBOX) as db:
            owner(db, state)
            return [
                [r, t, json.loads(raw)]
                for r, t, raw in db.execute(
                    "SELECT rev,at_ms,body FROM received ORDER BY rev"
                )
            ]

    @contextmanager
    def transaction(self, at, stage):
        with opened(self.folder, AGENT, True) as db:
            state = state_of(db, self.scope)
            need(positive(at) and at >= state["time"] and state["active"])
            state["time"] = at
            yield state
            db.execute("UPDATE agent SET body=? WHERE k=1", (pack(state),))
            self.hook(stage + ":before")
        self.hook(stage + ":after")

    def revoke(self, at):
        with self.transaction(at, "revoke") as state:
            state["active"] = False

    def receive(self, packet, at):
        role = validate(packet)
        _, rev, end = packet[:3]
        need(positive(at) and rev <= at)
        with self.transaction(at, role) as s:
            if rev < s["rev"]:
                return "old"
            if s["intent"]:
                return "uncertain"
            if rev > s["rev"]:
                # Even a late, expired revision supersedes an older sheet
                # whose advertised window could have been longer.
                s.update(
                    rev=rev,
                    end=end,
                    base=None,
                    patch=None,
                    closed=False,
                    conflict=False,
                )
            if s["conflict"]:
                return "conflict"
            if s["end"] != end or (s[role] is not None and s[role] != packet):
                s["conflict"] = True
                return "conflict"
            if at >= end:
                return "expired"
            if s[role] is not None:
                return "duplicate"
            s[role] = packet
            try:
                rows = effective(s)
            except ValueError:
                s["conflict"] = True
                return "conflict"
            s["known"].update(
                {sku: row[1:] for sku, row in rows.items() if sku in s["watches"]}
            )
            return "stored"

    def post(
        self,
        at,
        *,
        consent,
        readback=False,
        available=True,
        lose_reply=False,
        partial=False,
    ):
        """Store a single candidate batch locally. Never an authority to send.

        readback=True assumes exclusive fenced ownership and an authoritative
        persistent inbox. Without it an interrupted in-flight attempt stays held.
        """
        need(consent is True)
        need(all(type(x) is bool for x in (readback, available, lose_reply, partial)))
        with self.transaction(at, "intent") as s:
            if s["intent"]:
                if not readback:
                    return "uncertain"
            else:
                if s["conflict"]:
                    return "conflict"
                if s["closed"]:
                    return "closed"
                if at >= s["end"]:
                    return "expired"
                if not s["base"] or (s["base"][3] and not s["patch"] and not partial):
                    return "waiting"
                batch = pick(s)
                if not batch:
                    return "empty"
                s["intent"] = {
                    "made": at,
                    "rev": s["rev"],
                    "end": s["end"],
                    "items": batch,
                }
            ticket = s["intent"]
        # The two commits are intentionally independent. Do not infer receipt
        # from an application timeout. Only a matching inbox row is conclusive.
        with self.transaction(at, "ack") as s:
            need(ticket == s["intent"])
            if not available:
                return "unavailable"
            rev = ticket["rev"]
            with opened(self.folder, INBOX, True) as box:
                owner(box, s)
                saved = box.execute(
                    "SELECT at_ms,body FROM received WHERE rev=?", (rev,)
                ).fetchone()
                if saved is not None:
                    need(
                        saved[1] == pack(ticket)
                        and ticket["made"] <= saved[0] <= at
                        and saved[0] < ticket["end"]
                    )
                    status = "proven"
                elif at >= ticket["end"]:
                    s["intent"] = None
                    s["closed"] = True
                    return "expired"
                else:
                    need(at >= ticket["made"] and at >= rev)
                    box.execute(
                        "INSERT INTO received VALUES(?,?,?)", (rev, at, pack(ticket))
                    )
                    status = "stored"
                    self.hook("inbox:before")
            if status == "stored":
                self.hook("inbox:after")
            if lose_reply:
                return "uncertain"
            for _, sku, stamp, _ in ticket["items"]:
                s["used"][sku] = stamp
            s["intent"] = None
            s["closed"] = True
            return status
