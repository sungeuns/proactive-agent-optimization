"""Offline multi-product change feed for one fixed Korean guest catalog.

One seller snapshot plus a bounded run of changes. The host independently
checks the source, newest revision and permission. All results require a
fresh cart check. This module cannot display, send or purchase anything.
"""

import ctypes as ct
import hashlib
import json
import os
import re
import sqlite3
import sys
import tempfile
from contextlib import closing, contextmanager
from pathlib import Path

from . import lantern_flash as f
from . import lantern_latch_pulse_csv as importer
from . import lantern_latch_pulse_wire as wire

encode, need = f.encode, f.need
WINDOW = 32
LIMIT = 12 * 1024 * 1024


def parse(raw):
    need(type(raw) is bytes and 0 < len(raw) <= LIMIT)
    return json.loads(raw.decode("ascii"), object_pairs_hook=f.unique)


def digest(doc):
    return hashlib.sha256(encode(doc)).hexdigest()


def series_id(key):
    need(type(key) is str and re.fullmatch("[a-zA-Z][a-zA-Z0-9_.-]{0,47}", key))


def totals(table):
    need(type(table) is dict and 1 <= len(table) <= 2000)
    seen = set()
    for sku, price in table.items():
        need(type(sku) is str and re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9_.-]{0,49}", sku))
        need(sku.lower() not in seen)
        seen.add(sku.lower())
        f.positive(price)


def checkpoint(series, seq, at, prices):
    f.positive(seq)
    need(type(at) is int and 0 < at < 253402300800000)
    return [seq, at, digest([series, seq, at, prices])]


def install(tmp, path):
    """Atomic no-replace publication on Linux, even if the creator exits immediately."""
    need(sys.platform == "linux")
    rename = getattr(ct.CDLL(None, use_errno=True), "renameat2", None)
    if rename is None:
        raise OSError("renameat2 unavailable")
    rename.argtypes = [ct.c_int, ct.c_char_p, ct.c_int, ct.c_char_p, ct.c_uint]
    rename.restype = ct.c_int
    # Absolute paths ignore the directory descriptors. RENAME_NOREPLACE is 1.
    if rename(-100, os.fsencode(tmp), -100, os.fsencode(path), 1):
        code = ct.get_errno()
        raise OSError(code, os.strerror(code))


def create(path, role, state):
    """Publish a completed private database without replacing any previous file."""
    need(path == path.resolve())
    body = encode(state)
    need(len(body) <= LIMIT)
    with tempfile.TemporaryDirectory(dir=path.parent) as folder:
        tmp = Path(folder) / "state.db"
        os.close(os.open(tmp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        with closing(sqlite3.connect(tmp)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE pulse(role TEXT PRIMARY KEY, state BLOB)")
            db.execute("INSERT INTO pulse VALUES (?, ?)", (role, body))
        install(tmp, path)


@contextmanager
def locked(path, role):
    path = Path(path).absolute()
    f.safe(path)
    with (
        closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=3)) as db,
        db,
    ):
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA secure_delete=ON")
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            "SELECT state FROM pulse WHERE role=? AND length(state)<=?", (role, LIMIT)
        ).fetchone()
        need(row is not None)
        state = parse(row[0])
        yield state
        raw = encode(state)
        need(len(raw) <= LIMIT)
        if raw != row[0]:
            db.execute("UPDATE pulse SET state=? WHERE role=?", (raw, role))


def public(s, after):
    need(type(after) is int and 0 <= after <= s["head"][0])
    info = {"v": 1, "series": s["series"]}
    if after == 0:
        return info | {"head": s["head"], "prices": s["prices"]}
    gap = s["head"][0] - after
    need(gap <= len(s["log"]))
    start = len(s["log"]) - gap
    base = s["head"] if not gap else s["log"][start][0]
    return info | {"base": base, "steps": [step for _, step in s["log"][start:]]}


def fetch(path, after, *, compact=False):
    """Pass 0 to enroll. A missing revision outside the retained window fails closed."""
    with locked(path, "publisher") as state:
        doc = public(state, after)
        return wire.pack(doc, state["prices"]) if compact else doc


def publish(path, series, raw):
    """Ingest one complete dated export, including on a day without price changes."""
    path = Path(path).absolute()
    series_id(series)
    source = importer.read(raw)
    at, items = source["at"], source["items"]
    prices = {key: price + fee for key, (price, fee, _) in items.items()}
    totals(prices)
    identity = digest({key: v[2] for key, v in items.items()})
    signature = hashlib.sha256(raw).hexdigest()
    if not path.exists():
        state = {
            "series": series,
            "identity": identity,
            "input": signature,
            "log": [],
            "head": checkpoint(series, 1, at, prices),
            "prices": prices,
        }
        create(path, "publisher", state)
        return public(state, 0)
    with locked(path, "publisher") as state:
        need(series == state["series"] and identity == state["identity"])
        prior = state["prices"]
        need(prior.keys() == prices.keys())
        seq, before, _ = state["head"]
        if signature == state["input"]:
            return public(state, seq - 1)
        need(at > before)
        changes = [
            [key, prior[key], prices[key]]
            for key in sorted(prices)
            if prior[key] != prices[key]
        ]
        head = checkpoint(series, seq + 1, at, prices)
        state["log"].append([state["head"], [seq + 1, at, changes, head[2]]])
        state.update(
            log=state["log"][-WINDOW:], head=head, prices=prices, input=signature
        )
        return public(state, seq)


def reply(s, status):
    return {
        "status": status,
        "through": s["head"][0],
        "pending": s.get("pending", {}),
        "may_display": False,
    }


def validate(doc, series, keys, versions=(1,)):
    f.fields(doc, "v series " + keys)
    need(type(doc["v"]) is int and doc["v"] in versions and doc["series"] == series)
    need(len(encode(doc)) <= LIMIT)


def enroll(path, series, caps, doc, expected_seq):
    """Enroll once without notifying about prices which were already in budget."""
    series_id(series)
    f.positive(expected_seq)
    validate(doc, series, "head prices")
    prices = doc["prices"]
    totals(prices)
    totals(caps)
    need(caps.keys() <= prices.keys())
    head = doc["head"]
    need(type(head) is list and len(head) == 3)
    need(head == checkpoint(series, *head[:2], prices) and head[0] == expected_seq)
    state = {
        "series": series,
        "head": head,
        "caps": caps,
        "prices": prices,
        "pending": {},
    }
    create(Path(path).absolute(), "agent", state)
    return reply(state, "enrolled")


def changes(s, step):
    need(type(step) is list and len(step) == 4)
    seq, at, rows, stamp = step
    n, last, _ = s["head"]
    need(type(seq) is int and seq == n + 1 and type(at) is int and at > last)
    prices, caps, pending = s["prices"], s["caps"], s["pending"]
    need(type(rows) is list and len(rows) <= len(prices))
    previous = ""
    for row in rows:
        need(type(row) is list and len(row) == 3)
        key, old, new = row
        f.positive(old)
        f.positive(new)
        need(
            type(key) is str
            and previous < key
            and prices.get(key) == old
            and old != new
        )
        previous = key
        prices[key] = new
        if key not in caps:
            continue
        if new > caps[key]:
            pending.pop(key, None)
        elif old > caps[key]:
            pending[key] = {"origin": seq}
    head = checkpoint(s["series"], seq, at, prices)
    need(head[2] == stamp)
    s["head"] = head


def sync(path, doc, expected_seq):
    """One atomic catch-up. Intermediate expired offers cannot escape the transaction."""
    with locked(path, "agent") as s:
        if s.get("closed"):
            return reply(s, "withdrawn")
        f.positive(expected_seq)
        need(expected_seq >= s["head"][0])
        validate(doc, s["series"], "base steps", (1, 2))
        signature = digest(doc)
        if expected_seq == s["head"][0] and signature == s.get("last"):
            return reply(s, "duplicate")
        need(encode(doc["base"]) == encode(s["head"]))
        if doc["v"] == 2:
            doc = wire.expand(doc, s["prices"])
        steps = doc["steps"]
        need(type(steps) is list and len(steps) <= WINDOW)
        need(s["head"][0] + len(steps) == expected_seq)
        if not steps:
            return reply(s, "unchanged")
        for step in steps:
            changes(s, step)
        for key, work in s["pending"].items():
            work.update(through=expected_seq, total=s["prices"][key])
        s["last"] = signature
        return reply(s, "updated")


def ack(path, through):
    """Acknowledge the whole observed batch only after the host durably handles it."""
    with locked(path, "agent") as s:
        if s.get("closed"):
            return reply(s, "withdrawn")
        f.positive(through)
        need(through == s["head"][0])
        s["pending"] = {}
        return reply(s, "acked")


def withdraw(path):
    with locked(path, "agent") as s:
        seq = s["head"][0]
        s.clear()
        s.update(closed=True, head=[seq])
        return reply(s, "withdrawn")
