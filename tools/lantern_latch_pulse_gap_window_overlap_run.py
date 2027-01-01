"""One private watch of comparable, seller-confirmed delivered totals. Local pilot."""

import hashlib
import json
import os
import re
import sqlite3
import stat
import sys
import tempfile
from contextlib import closing
from pathlib import Path

LIMIT = 2 * 1024 * 1024
MODES = ("html", "json", "run")
IDENT = r"[A-Za-z0-9][A-Za-z0-9_.-]{0,49}"
SERIES = r"[A-Za-z][A-Za-z0-9_.-]{0,47}"
VERSION = "offerwatch-run-local-1"
AGE = 10800


def need(ok):
    if not ok:
        raise ValueError("hold")


def positive(n, bound=9_999_999_999):
    need(type(n) is int and 0 < n <= bound)


def amount(n):
    positive(n, 999_999_999_999)


def name(text, pattern):
    need(type(text) is str and re.fullmatch(pattern, text))


def encode(data):
    return json.dumps(
        data, ensure_ascii=True, sort_keys=True, separators=(",", ":")
    ).encode("ascii")


def decode(raw):
    def unique(pairs):
        result = dict(pairs)
        need(len(result) == len(pairs))
        return result

    return json.loads(raw.decode("utf-8"), object_pairs_hook=unique)


def table(series, now, rows):
    text = [
        '<!doctype html><html lang="ko"><meta charset="utf-8"><title>배송 포함 가격</title>',
        f"<h1>{series}</h1><p>관측 초 {now}</p>",
        "<table><tr><th>상품</th><th>배송 포함 원</th></tr>",
    ]
    text.extend(f"<tr><td>{sku}</td><td>{price:,}</td></tr>" for sku, price in rows)
    return "\n".join([*text, "</table></html>"]).encode()


def render(mode, series, times, rows):
    if mode == "run":
        return encode(["OfferWatch-Run-1", series, times, rows])
    if mode == "json":
        return encode(["OfferWatch-Now-1", series, times[-1], rows])
    return table(series, times[-1], rows)


def publish(mode, series, tables):
    """Each missing hour in the source must be supplied as an empty observation."""
    name(series, SERIES)
    need(mode in MODES and type(tables) is list and 1 <= len(tables) <= 8)
    times = []
    spellings = {}
    for item in tables:
        need(type(item) in (tuple, list) and len(item) == 2)
        t, totals = item
        positive(t)
        need(not times or times[-1] < t)
        times.append(t)
        need(type(totals) is dict and len(totals) <= 2000)
        for sku, price in totals.items():
            name(sku, IDENT)
            amount(price)
            need(spellings.setdefault(sku.lower(), sku) == sku)
    rows = []
    for sku, price in sorted(tables[-1][1].items()):
        if mode == "run":
            values = []
            for _, prices in reversed(tables):
                if sku not in prices:
                    break
                values.append(prices[sku])
            rows.append([sku, values[::-1]])
        else:
            rows.append([sku, price])
    body = render(mode, series, times, rows)
    need(len(body) <= LIMIT)
    return body


def parse(mode, series, raw, at):
    need(type(raw) is bytes and 0 < len(raw) <= LIMIT and mode in MODES)
    if mode == "html":
        text = raw.decode("utf-8")
        rows = [
            [key, int(price.replace(",", ""))]
            for key, price in re.findall(
                r"<tr><td>([A-Za-z0-9_.-]{1,50})</td><td>([0-9,]{1,15})</td></tr>", text
            )
        ]
        times = [at]
    else:
        doc = decode(raw)
        need(type(doc) is list and len(doc) == 4 and doc[1] == series)
        times = doc[2] if mode == "run" else [doc[2]]
        rows = doc[3]
    need(type(times) is list and 1 <= len(times) <= 8 and times[-1] == at)
    prev = 0
    for t in times:
        positive(t)
        need(prev < t)
        prev = t
    need(type(rows) is list and len(rows) <= 2000)
    result = {}
    last = ""
    seen = set()
    for row in rows:
        need(type(row) is list and len(row) == 2)
        key, cost = row
        name(key, IDENT)
        need(last < key and key.lower() not in seen)
        seen.add(key.lower())
        last = key
        values = cost if mode == "run" else [cost]
        need(type(values) is list and 1 <= len(values) <= len(times))
        for value in values:
            amount(value)
        result[key] = values
    # Round trip also checks the version, authority label, clock and all visible text.
    need(render(mode, series, times, rows) == raw)
    return times, result


def view(status, **extra):
    return dict(status=status, may_display=False, scheduled=False, sent=False, **extra)


def finish(status):
    return {"closed": status}, view(status)


def validate(user):
    need(
        type(user) is dict
        and set(user) == {"mode", "wait", "series", "sku", "stop", "cap"}
    )
    need(user["mode"] in MODES and type(user["wait"]) is bool)
    name(user["series"], SERIES)
    name(user["sku"], IDENT)
    positive(user["stop"])
    amount(user["cap"])


def overlap(old, times, values):
    """Check only history still disclosed. A later absence can hide an earlier run."""
    before, prices = old["times"], old["values"]
    need(times[0] >= before[0])
    prior = before[-1]
    if times[0] > prior:
        return False
    shared = [t for t in times if t <= prior]
    need(shared == [t for t in before if t >= times[0]])
    added = len(times) - len(shared)
    if len(values) > added:
        need(values[:-added] == prices[-len(shared) :])
    elif len(values) == added:
        # A run beginning immediately after a known price cannot have a missing predecessor.
        need(not prices)
    return True


def decide(old, user, now, at, raw):
    """One consumed decision per new visit. No queue, display or delivery right."""
    validate(user)
    positive(now)
    positive(at)
    need(at <= now < user["stop"])
    mode = user["mode"]
    times, catalog = parse(mode, user["series"], raw, at)
    values = catalog.get(user["sku"], [])
    stamp = hashlib.sha256(raw).hexdigest()
    active = old and "start" in old
    shared = True
    if old:
        prior = old["times"][-1]
        need(at >= prior and now >= old["clock"])
        if at == prior:
            need(stamp == old["stamp"])
            return old | {"clock": now}, view("replay")
        if mode == "run":
            shared = overlap(old, times, values)
    state = {
        "user": user,
        "clock": now,
        "times": times,
        "values": values,
        "stamp": stamp,
    }
    if not active:
        if not values:
            return (state, view("waiting")) if user["wait"] else finish("missed")
        return state | {"start": now}, view("started")
    state["start"] = old["start"]
    if not values:
        return state, view("missing")
    if not old["values"] or not shared:
        return state, view("resumed")
    cap = user["cap"]
    if values[-1] <= cap:
        evidence = (
            zip(reversed(times), reversed(values))
            if mode == "run"
            else [(prior, old["values"][-1])]
        )
        for t, value in evidence:
            if t < max(prior, old["start"], now - AGE):
                break
            if value > cap:
                return state, view("review", observed=at, total=values[-1], over_at=t)
    return state, view("empty")


def connect(path):
    return sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=5)


def begin(db):
    db.execute("PRAGMA trusted_schema=OFF")
    db.execute("PRAGMA secure_delete=ON")
    db.execute("BEGIN IMMEDIATE")


def handle(path, op, now=None, at=None, raw=None, user=None):
    """A private directory controlled by one owner is required."""
    path = Path(path).absolute()
    need(path.resolve() == path and op in ("init", "sync", "withdraw"))
    if op == "init":
        state, reply = decide(None, user, now, at, raw)
        with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
            local = Path(tmp) / "watch.db"
            os.close(os.open(local, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
            with closing(connect(local)) as db, db:
                begin(db)
                db.execute(
                    "CREATE TABLE watch(version TEXT PRIMARY KEY,state BLOB NOT NULL)"
                )
                db.execute("INSERT INTO watch VALUES(?,?)", (VERSION, encode(state)))
            os.link(local, path)
        return reply
    need(user is None)
    if op == "withdraw":
        need(raw is None and at is None and now is None)
    else:
        positive(now)
        positive(at)
        need(at <= now and type(raw) is bytes and 0 < len(raw) <= LIMIT)
    info = path.stat()
    need(
        stat.S_ISREG(info.st_mode)
        and info.st_uid == os.getuid()
        and info.st_nlink == 1
        and not info.st_mode & 0o077
    )
    with closing(connect(path)) as db, db:
        begin(db)
        row = db.execute(
            "SELECT state FROM watch WHERE version=? AND length(state)<=4096",
            (VERSION,),
        ).fetchone()
        need(row and type(row[0]) is bytes)
        old = decode(row[0])
        if op == "withdraw":
            state, reply = finish("withdrawn")
        elif "closed" in old:
            need(old["closed"] in ("expired", "withdrawn", "missed"))
            return view(old["closed"])
        elif now >= old["user"]["stop"]:
            state, reply = finish("expired")
        else:
            state, reply = decide(old, old["user"], now, at, raw)
        if state != old:
            db.execute(
                "UPDATE watch SET state=? WHERE version=?", (encode(state), VERSION)
            )
    return reply


def main(args):
    op, *rest = args
    if op == "publish":
        mode, series = rest
        raw = sys.stdin.buffer.read(8 * LIMIT + 1)
        need(len(raw) <= 8 * LIMIT)
        return publish(mode, series, decode(raw))
    if op == "withdraw":
        (path,) = rest
        return encode(handle(path, op))
    need(op in ("init", "sync"))
    path = rest.pop(0)
    user = None
    if op == "init":
        with open(rest.pop(0), "rb") as f:
            settings = f.read(4097)
        need(len(settings) <= 4096)
        user = decode(settings)
    at, now = rest
    for n in (at, now):
        name(n, r"[1-9][0-9]{0,9}")
    return encode(
        handle(path, op, int(now), int(at), sys.stdin.buffer.read(LIMIT + 1), user)
    )


if __name__ == "__main__":
    try:
        body = main(sys.argv[1:])
        sys.stdout.buffer.write(body if sys.argv[1] == "publish" else body + b"\n")
    except (
        ValueError,
        OSError,
        sqlite3.Error,
        TypeError,
        IndexError,
        KeyError,
        OverflowError,
        RecursionError,
    ):
        print("hold", file=sys.stderr)
        raise SystemExit(2) from None
