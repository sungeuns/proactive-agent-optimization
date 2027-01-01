"""One requested future sale per local subscription. No browser, cart or checkout."""

import os
import sqlite3
import stat
import time
from contextlib import closing, contextmanager
from http.client import HTTPException
from pathlib import Path
from subprocess import TimeoutExpired

from .offerwatch_renew_watchlist import SKU, fresh, host, integer, require


@contextmanager
def state(directory, origin):
    host(origin)
    folder = Path(directory).absolute()
    require(folder.resolve() == folder, "select a private directory without symlinks")
    folder.mkdir(mode=0o700, exist_ok=True)
    info = folder.lstat()
    require(
        info.st_uid == os.geteuid()
        and stat.S_IMODE(info.st_mode) == 0o700
        and stat.S_ISDIR(info.st_mode),
        "private directory mode 0700 required",
    )
    p = folder / "watch.sqlite"
    fd = os.open(p, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        info = os.fstat(fd)
        require(
            stat.S_ISREG(info.st_mode)
            and info.st_nlink == 1
            and info.st_uid == os.geteuid()
            and stat.S_IMODE(info.st_mode) == 0o600
        )
    finally:
        os.close(fd)
    with closing(sqlite3.connect(p, timeout=2)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA secure_delete=ON")
        with db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                "CREATE TABLE IF NOT EXISTS shop(single INTEGER PRIMARY KEY CHECK(single=1),origin TEXT,last REAL)"
            )
            db.execute("INSERT OR IGNORE INTO shop VALUES (1,?,0)", (origin,))
            require(
                db.execute("SELECT origin FROM shop").fetchone() == (origin,),
                "use a separate directory for each store",
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS watch(id INTEGER PRIMARY KEY,sku TEXT,base INTEGER,cap INTEGER,added REAL,until REAL)"
            )
        yield db


def prune(db, now):
    db.execute("BEGIN IMMEDIATE")
    require(
        db.execute("SELECT last FROM shop").fetchone()[0] <= now, "clock moved backward"
    )
    db.execute("UPDATE shop SET last=?", (now,))
    db.execute("DELETE FROM watch WHERE until<=?", (now,))


def pending(db, now):
    with db:
        prune(db, now)
        return [
            dict(zip(("id", "sku", "base", "cap", "added", "until"), r))
            for r in db.execute("SELECT * FROM watch ORDER BY id")
        ]


def remove(db, pid):
    with db:
        return db.execute("DELETE FROM watch WHERE id=?", (integer(pid),)).rowcount


def add(db, pid, sku, cap, hours, data, now):
    integer(pid, 1, 2147483647)
    integer(cap)
    integer(hours, 1, 720)
    _, products = data
    item = products.get(pid)
    require(
        item
        and item.sku == sku
        and item.stock
        and item.live == item.regular
        and (item.start is None or item.start > now),
        "select a regular-price in-stock item by id and SKU",
    )
    require(cap < item.total, "budget must be below the current total")
    with db:
        prune(db, now)
        require(
            db.execute("SELECT COUNT(*) FROM watch").fetchone()[0] < 100,
            "too many watches",
        )
        require(
            not db.execute("SELECT 1 FROM watch WHERE id=?", (pid,)).fetchone(),
            "already watching",
        )
        db.execute(
            "INSERT INTO watch VALUES(?,?,?,?,?,?)",
            (pid, sku, item.total, cap, now, now + hours * 3600),
        )
    return {
        "status": "added",
        "sku": sku,
        "base": item.total,
        "until": now + hours * 3600,
    }


def candidates(products, at, watches, now):
    for w in watches:
        item = products.get(w["id"])
        if (
            not item
            or not item.stock
            or item.sku != w["sku"]
            or not SKU.fullmatch(item.sku)
            or item.sale is None
        ):
            continue
        until = min(item.end, w["until"])
        if (
            w["added"] < item.start <= at <= now < until - 0.55
            and item.sale == item.live
            and item.total <= w["cap"] < w["base"]
        ):
            yield item, until


def decide(db, sent, data, now):
    at, products = data
    fresh(sent, at, now)
    with db:
        prune(db, now)
        watches = [
            dict(zip(("id", "sku", "base", "cap", "added", "until"), r))
            for r in db.execute(
                "SELECT * FROM watch WHERE added<=? ORDER BY id", (sent,)
            )
        ]
        match = sorted(
            candidates(products, at, watches, now),
            key=lambda pair: (pair[1], pair[0].id),
        )
        # A claim commits before external delivery. Never retry an ambiguous OS response.
        for item, _ in match:
            db.execute("DELETE FROM watch WHERE id=?", (item.id,))
    return match


def wake(products, now, normal):
    # Do not encode a particular user's selection or budget into boundary requests.
    return min(
        [normal]
        + [p.start + 0.35 for p in products.values() if p.start and p.start > now]
    )


def run(
    db,
    fetch,
    emit,
    interval,
    notify=None,
    limit=None,
    clock=time.time,
    sleep=time.sleep,
):
    """Host consumes JSON by default. Notification transport is opt-in."""
    count = 0
    errors = 0
    while True:
        if not pending(db, clock()):
            emit({"status": "empty"})
            return
        sent = clock()
        count += 1
        normal = sent + interval
        try:
            data = fetch()
            found = decide(db, sent, data, clock())
        except (OSError, ValueError, RecursionError, HTTPException) as exc:
            if isinstance(exc, ValueError) and str(exc) == "clock moved backward":
                raise
            errors += 1
            emit({"status": "unavailable"})
            due = sent + min(1800, interval * 2 ** min(errors - 1, 5))
        else:
            errors = 0
            due = wake(data[1], clock(), normal)
            for item, until in found:
                event = {
                    "sku": item.sku,
                    "id": item.id,
                    "total_krw": item.total,
                    "until": until,
                    "as_of": data[0],
                }
                status = "candidate"
                if clock() >= min(sent + 3, until - 0.53):
                    status = "late"
                elif notify:
                    try:
                        status = "submitted" if notify(item, until) else "unconfirmed"
                    except (OSError, TimeoutExpired):
                        status = "unconfirmed"
                emit({"status": status, **event})
            if not found:
                emit({"status": "waiting", "next": due})
        if count == limit:
            return
        if not pending(db, clock()):
            return
        # Recheck local revocation and expiry during long sleeps.
        while (delay := due - clock()) > 0:
            sleep(min(5, delay))
            if not pending(db, clock()):
                return
