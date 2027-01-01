"""One private, opt-in delivered-price watch. No sender, network or checkout."""

import argparse
import json
import os
import secrets
import sqlite3
import stat
import time
from contextlib import contextmanager
from pathlib import Path

from tools import offerwatch_renew_postage as postage

p = postage.p
need = p.need
LIMIT = 20000
EMPTY = {"status": "empty"}


def now():
    return time.time_ns() // 1000000


def parse(text):
    """An explicit row is evidence. Omission never implies a lower price."""
    raw = postage.clean(text)
    if raw.startswith("{"):
        d = postage.expand(postage.read(raw))
        return d["scope"], [r + [True, None] for r in d["past"]] + [d["now"]]
    header, *lines = raw.split("\n")
    need(header == postage.HEADER and 1 <= len(lines) <= LIMIT)
    key = None
    rows = []
    for line in lines:
        names = line.split(",")
        need(len(names) == 9 and names[7] in ("0", "1"))
        key = key or names[:3]
        need(key == names[:3])
        r, t, u, f, ok, end = map(postage.decimal, names[3:])
        x = [r, t, u, f, ok == 1, end]
        p.validate([x])
        if rows:
            need(0 < r - rows[-1][0] <= t - rows[-1][1])
        rows.append(x)
    p.scope(key)
    return key, rows


def safe_path(path):
    path = Path(path).absolute()
    need(path == path.resolve())
    home = path.parent.stat()
    need(home.st_uid == os.getuid() and stat.S_IMODE(home.st_mode) == 0o700)
    return path


@contextmanager
def local(path, *, readonly=False, create=False):
    dbpath = safe_path(path)
    if create:
        fd = os.open(dbpath, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
    info = dbpath.lstat()
    need(
        stat.S_ISREG(info.st_mode)
        and info.st_uid == os.getuid()
        and stat.S_IMODE(info.st_mode) == 0o600
        and info.st_nlink == 1
    )
    db = sqlite3.connect(
        dbpath.as_uri() + ("?mode=ro" if readonly else "?mode=rw"),
        uri=True,
        timeout=5,
        isolation_level=None,
    )
    try:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("BEGIN" if readonly else "BEGIN IMMEDIATE")
        if create:
            db.execute(
                "CREATE TABLE watch (id INTEGER PRIMARY KEY CHECK(id=1), data TEXT NOT NULL)"
            )
            record = {}
        else:
            record = json.loads(
                db.execute("SELECT data FROM watch WHERE id=1").fetchone()[0]
            )
            need(record["format"] == "pocket-1")
        yield record
        if not readonly:
            db.execute("INSERT OR REPLACE INTO watch VALUES(1,?)", (p.pack(record),))
        db.commit()
    finally:
        db.close()


def fresh(x, at):
    need(x[1] <= at and at + 1000 < min(x[5], x[1] + postage.AGE + 1))


def start(path, text, budget, consent):
    key, rows = parse(text)
    current = rows[-1]
    need(consent is True and p.number(budget, 10**11, 1))
    fresh(current, now())
    with local(path, create=True) as d:
        d.update(
            format="pocket-1",
            scope=key,
            anchor=current[0],
            budget=budget,
            active=True,
            rows=[current],
            pending=None,
            ready=None,
        )
    return {"status": "watching", "revision": current[0]}


def merge(old, incoming, anchor):
    need(incoming[-1][0] >= old[-1][0])
    result = {r[0]: r for r in old}
    for row in incoming:
        if row[0] < anchor:
            continue
        prev = result.get(row[0])
        if prev is not None:
            need(
                prev[:5] == row[:5]
                and (prev[5] is None or row[5] is None or prev[5] == row[5])
            )
            if row[5] is None:
                continue
        result[row[0]] = row
    need(len(result) <= LIMIT)
    rows = [result[k] for k in sorted(result)]
    for i, row in enumerate(rows[1:]):
        before = rows[i]
        need(row[0] - before[0] <= row[1] - before[1])
    return rows


def visible(d, at):
    msg = d["ready"]
    if not (d["active"] and msg and msg["checked"] <= at < msg["until"]):
        return EMPTY.copy()
    return {k: v for k, v in msg.items() if k != "checked"}


def consider(d, rows, at):
    if not d["active"]:
        return {"status": "revoked"}
    last = rows[-1]
    rev, t, u, f, available, end = last
    if rev != d["rows"][-1][0]:
        d["pending"] = d["ready"] = None
    d["rows"] = rows
    if d["ready"]:
        if visible(d, at)["status"] == "ready":
            return {"status": "queued", "revision": rev}
        d["ready"] = None
    fresh(last, at)
    if rev <= d["anchor"] or not available or u + f > d["budget"]:
        return {"status": "skip"}
    if not any(r[4] and r[2] + r[3] > d["budget"] for r in rows[:-1]):
        gaps = rev - d["anchor"] + 1 - len(rows)
        if gaps:
            for i, r in enumerate(rows[1:]):
                if r[0] != rows[i][0] + 1:
                    return {
                        "status": "incomplete",
                        "missing": gaps,
                        "next": rows[i][0] + 1,
                    }
        return {"status": "skip"}
    if d["pending"] is None:
        d["pending"] = [secrets.token_hex(16), at]
    need(t <= d["pending"][1] <= at < end)
    return {"status": "ask", "revision": rev, "ticket": d["pending"][0]}


def sync(path, text):
    with local(path) as d:
        if not d["active"]:
            return {"status": "revoked"}
        try:
            key, rows = parse(text)
            need(key == d["scope"])
            merged = merge(d["rows"], rows, d["anchor"])
            return consider(d, merged, now())
        except (ValueError, TypeError, KeyError, RecursionError):
            d["pending"] = d["ready"] = None
            return {"status": "hold"}


def confirm(path, q):
    with local(path) as d:
        if not d["active"]:
            return {"status": "revoked"}
        at = now()
        pending = d["pending"]
        need(type(q) is dict and pending and q.get("ticket") == pending[0])
        d["pending"] = None
        try:
            need(
                set(q)
                == {
                    "scope",
                    "revision",
                    "ticket",
                    "checked",
                    "unit",
                    "fee",
                    "available",
                    "until",
                }
            )
            current = d["rows"][-1]
            rev, t, u, f, _, end = current
            fresh(current, at)
            need(
                q["scope"] == d["scope"]
                and p.number(q["revision"], 2**53, 1)
                and q["revision"] == rev
            )
            need(
                p.number(q["checked"], at + 1, pending[1])
                and p.number(q["until"], p.MAX_TIME, at + 1001)
            )
            need(
                type(q["available"]) is bool
                and p.number(q["unit"], 10**10, 1)
                and p.number(q["fee"])
            )
            if not q["available"] or q["unit"] + q["fee"] > d["budget"]:
                return {"status": "skip"}
            if (q["unit"], q["fee"]) != (u, f):
                return {"status": "refresh"}
            d["ready"] = {
                "status": "ready",
                "revision": rev,
                "sku": d["scope"][1],
                "total": u + f,
                "currency": "KRW",
                "checked": q["checked"],
                "until": min(end, q["until"], t + postage.AGE + 1),
            }
            return visible(d, at)
        except (ValueError, TypeError, KeyError):
            return {"status": "hold"}


def inbox(path):
    with local(path, readonly=True) as d:
        return visible(d, now())


def take(path):
    with local(path) as d:
        record = visible(d, now())
        if record["status"] == "ready":
            d["anchor"] = record["revision"]
            d["rows"] = d["rows"][-1:]
            d["ready"] = d["pending"] = None
        return record


def revoke(path):
    with local(path) as d:
        d.clear()
        d.update(format="pocket-1", active=False, ready=None, pending=None)
    return {"status": "revoked"}


def load(name):
    with Path(name).open("rb") as f:
        raw = f.read(p.LIMIT + 1)
    need(len(raw) <= p.LIMIT)
    return raw.decode("ascii")


def main(args=None):
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="op", required=True)
    for name in ("start", "sync", "confirm", "read", "take", "revoke", "mcp", "demo"):
        command = sub.add_parser(name)
        if name == "demo":
            continue
        command.add_argument("path", type=Path)
        if name in ("start", "sync", "confirm"):
            command.add_argument("source")
        if name == "start":
            command.add_argument("budget", type=int)
            command.add_argument("--consent", action="store_true", required=True)
    action = cli.parse_args(args)
    try:
        if action.op == "mcp":
            from tools import offerwatch_renew_pocket_mcp

            return offerwatch_renew_pocket_mcp.main([str(action.path)])
        if action.op == "demo":
            from tools import offerwatch_renew_pocket_demo

            output = offerwatch_renew_pocket_demo.run()
        elif action.op == "start":
            output = start(
                action.path, load(action.source), action.budget, action.consent
            )
        elif action.op == "sync":
            output = sync(action.path, load(action.source))
        elif action.op == "confirm":
            output = confirm(action.path, postage.read(load(action.source)))
        else:
            output = {"read": inbox, "take": take, "revoke": revoke}[action.op](
                action.path
            )
        print(p.pack(output))
        return 2 if output.get("status") == "hold" else 0
    except (
        OSError,
        ValueError,
        TypeError,
        IndexError,
        KeyError,
        RecursionError,
        sqlite3.Error,
    ):
        print(p.pack({"status": "hold"}))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
