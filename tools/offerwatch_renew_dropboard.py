"""Experimental local DropBoard. Approved daily final prices for one fixed shop only."""

import io
import json
import os
import re
import sqlite3
import stat
import sys
import tempfile
import time
import zipfile
from contextlib import closing
from datetime import date
from pathlib import Path

MAX = 1000000000
DAY = 86400000
EPOCH = date(1970, 1, 1).toordinal()
LIMIT = 1048576
WIRE = 5 * LIMIT
STAMP = 0x44423130
HEADER = "day,shop,sku,price_minor"
APPROVE = "--approve-public-history"
PUBLIC = ("prices.html", "prices.jsonl", "drops.jsonl", "windows.html", "windows.jsonl")
BAD = (TypeError, ValueError, RecursionError, OverflowError, OSError, sqlite3.Error)


def need(ok):
    if not ok:
        raise ValueError("hold")


def encode(obj):
    return json.dumps(
        obj, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("ascii")


def lines(items):
    return b"".join(encode(item) + b"\n" for item in items)


def key(s):
    need(type(s) is str and re.fullmatch("[A-Za-z0-9][A-Za-z0-9_-]{0,31}", s))
    return s


def number(v, high=MAX):
    need(type(v) is int and 1 <= v <= high)
    return v


def integer(s):
    need(re.fullmatch("[1-9][0-9]{0,9}", s))
    return number(int(s))


def day(s):
    need(type(s) is str and re.fullmatch("20[0-9]{2}-[0-9]{2}-[0-9]{2}", s))
    return date.fromisoformat(s).toordinal()


def iso(d):
    return date.fromordinal(d).isoformat()


def today(ms):
    d = EPOCH + number(ms, 4102444799999) // DAY
    need(day(iso(d)) == d)
    return d


def stamp():
    return time.time_ns() // 1000000


def read_csv(raw, header, n):
    need(type(raw) is bytes and 0 < len(raw) <= LIMIT)
    rows = raw.decode("ascii").replace("\r\n", "\n").removesuffix("\n").split("\n")
    need(rows[0] == header and 2 <= len(rows) <= n + 1)
    for r in rows[1:]:
        yield r.split(",")


def parse(raw):
    days = {}
    shop = None
    for dt, name, code, amount in read_csv(raw, HEADER, 10000):
        if shop is None:
            shop = key(name)
        row = days.setdefault(day(dt), {})
        need(shop == name and key(code) not in row)
        row[code] = integer(amount)
    return shop, days


def proof(shop, days, d):
    """Higher prices delimit disjoint ranges of private budgets for each start."""
    for sku, amount in sorted(days[d].items()):
        peak = amount
        for offset in (1, 2, 3):
            prior = days.get(d - offset, {}).get(sku)
            if prior is None:
                break
            if prior > peak:
                yield {
                    "shop": shop,
                    "sku": sku,
                    "day": iso(d),
                    "amount": amount,
                    "entry": iso(d - offset + 1),
                    "floor": peak,
                    "previous": prior,
                }
                peak = prior


def html(items, history):
    fields = ["shop", "day", "sku", "amount"]
    if history:
        fields.extend(["entry", "floor", "previous"])
    # No scripts or hidden fields. Cell text is restricted to validated ASCII tokens.
    header = "".join("<th>" + x + "</th>" for x in fields)
    body = "".join(
        "<tr>" + "".join("<td>" + str(row[k]) + "</td>" for k in fields) + "</tr>"
        for row in items
    )
    return (
        '<!doctype html><html lang="en"><meta charset="utf-8"><title>OfferWatch</title>'
        "<table><caption>Single item total (KRW)</caption><thead><tr>"
        + header
        + "</tr></thead><tbody>"
        + body
        + "</tbody></table></html>\n"
    ).encode("ascii")


def public(shop, days, d):
    prices = [
        {"day": iso(d), "shop": shop, "sku": k, "amount": v}
        for k, v in sorted(days.get(d, {}).items())
    ]
    windows = list(proof(shop, days, d)) if prices else []
    drops = [
        {k: r[k] for k in ("shop", "sku", "day", "previous", "amount")}
        for r in windows
        if day(r["entry"]) == d
    ]
    return dict(
        zip(
            PUBLIC,
            [
                html(prices, False),
                lines(prices),
                lines(drops),
                html(windows, True),
                lines(windows),
            ],
            strict=True,
        )
    )


def pack(raw, approval):
    need(approval == APPROVE)
    shop, days = parse(raw)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for f, body in public(shop, days, max(days)).items():
            member = zipfile.ZipInfo(f, (2026, 12, 31, 0, 0, 0))
            member.create_system = 3
            member.external_attr = 0o100644 << 16
            z.writestr(member, body)
    return out.getvalue()


def objects(raw, fields):
    need(type(raw) is bytes and len(raw) <= WIRE)
    if not raw:
        return
    need(raw.endswith(b"\n"))
    for line in raw[:-1].split(b"\n"):
        need(len(line) <= 512)
        obj = json.loads(line.decode("ascii"))
        need(
            type(obj) is dict
            and set(obj) == set(fields.split())
            and encode(obj) == line
        )
        yield obj


def intervals(raw, shop, d):
    prev = None
    for row in objects(raw, "shop day sku amount entry floor previous"):
        sku = key(row["sku"])
        need(row["shop"] == shop and day(row["day"]) == d)
        need(0 <= d - day(row["entry"]) < 3)
        need(number(row["amount"]) <= number(row["floor"]) < number(row["previous"]))
        if prev is not None:
            need(prev["sku"] <= sku)
        if prev is not None and prev["sku"] == sku:
            need(
                prev["entry"] > row["entry"]
                and prev["previous"] == row["floor"]
                and prev["amount"] == row["amount"]
            )
        else:
            need(row["amount"] == row["floor"])
        prev = row
        yield row


def choose(rows, caps, baseline, last):
    for row in rows:
        k = row["sku"]
        if (
            k in caps
            and row["floor"] <= caps[k] < row["previous"]
            and day(row["entry"]) > max(baseline, last.get(k, 0))
        ):
            yield row


def read_watch(raw):
    caps = {}
    shop = None
    for name, sku, field in read_csv(raw, "shop,sku,cap", 1000):
        if shop is None:
            shop = key(name)
        need(name == shop and key(sku) not in caps)
        caps[sku] = integer(field)
    return shop, caps


def enrol(path, watch, clock=stamp):
    shop, caps = read_watch(watch)
    now = clock()
    d = today(now)
    target = place(path)
    with tempfile.TemporaryDirectory(dir=target.parent) as t:
        tmp = Path(t) / "local"
        os.close(os.open(tmp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        with closing(sqlite3.connect(tmp)) as db, db:
            db.execute(f"PRAGMA application_id={STAMP}")
            db.execute(
                "CREATE TABLE enrollment(id INTEGER PRIMARY KEY, shop TEXT, day INTEGER, checked INTEGER)"
            )
            db.execute(
                "CREATE TABLE interests(sku TEXT PRIMARY KEY, cap INTEGER, reserved INTEGER)"
            )
            db.execute("INSERT INTO enrollment VALUES(1,?,?,?)", (shop, d, now))
            db.executemany("INSERT INTO interests VALUES(?,?,0)", caps.items())
        need(today(clock()) == d)
        os.link(tmp, target)
    return {"status": "watching"}


def place(path):
    p = Path(path).absolute()
    need(p.parent.resolve(strict=True) == p.parent and ".." not in p.parts)
    return p


def connect(path):
    p = place(path)
    attr = p.lstat()
    need(stat.S_ISREG(attr.st_mode) and not attr.st_mode & 0o077 and attr.st_nlink == 1)
    db = sqlite3.connect(
        p.as_uri() + "?mode=rw", uri=True, timeout=4, isolation_level=None
    )
    try:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA synchronous=FULL")
        db.execute("PRAGMA secure_delete=ON")
        need(db.execute("PRAGMA journal_mode").fetchone() == ("delete",))
        need(db.execute("PRAGMA application_id").fetchone() == (STAMP,))
        return db
    except BaseException:
        db.close()
        raise


def verified(body, shop, d, now):
    result = {}
    for item in objects(body, "shop sku amount at until"):
        k = key(item["sku"])
        need(item["shop"] == shop and k not in result)
        number(item["amount"])
        start, end = item["at"], item["until"]
        need(
            today(start) == d
            and start <= now < number(end, 4102444799999) <= start + 60000
        )
        result[k] = item
    return result


def decide(db, op, raw, quotes, clock):
    need(op in ("status", "retire", "scan", "reserve"))
    if op == "retire":
        db.execute("DELETE FROM interests")
        db.execute("DELETE FROM enrollment")
    info = db.execute("SELECT shop,day,checked FROM enrollment WHERE id=1").fetchone()
    if not info:
        return {"status": "retired"}
    if op == "status":
        return {"status": "watching"}
    shop, base, checked = info
    now = clock()
    d = today(now)
    need(now >= checked and d >= base)
    caps = {}
    last = {}
    for sku, cost, entry in db.execute("SELECT sku,cap,reserved FROM interests"):
        caps[key(sku)] = number(cost)
        last[sku] = entry
    candidates = list(choose(intervals(raw, shop, d), caps, base, last))
    if op == "scan":
        return {
            "status": "check" if candidates else "idle",
            "items": [r["sku"] for r in candidates],
        }
    current = verified(quotes, shop, d, now)
    cards = []
    pending = []
    for row in candidates:
        sku = row["sku"]
        q = current.get(sku)
        if not q or q["amount"] != row["amount"]:
            pending.append(sku)
            continue
        expiry = min(q["until"], (d + 1 - EPOCH) * DAY)
        cards.append(
            {
                "shop": shop,
                "sku": sku,
                "entry": row["entry"],
                "amount": q["amount"],
                "until": expiry,
            }
        )
        db.execute(
            "UPDATE interests SET reserved=? WHERE sku=?", (day(row["entry"]), sku)
        )
    gate = clock()
    need(now <= gate and today(gate) == d and all(gate < r["until"] for r in cards))
    db.execute("UPDATE enrollment SET checked=? WHERE id=1", (gate,))
    return {
        "status": "reserved" if cards else "hold" if pending else "idle",
        "cards": cards,
        "pending": pending,
    }


def apply(path, op, raw=b"", quotes=b"", clock=stamp):
    if op == "enroll":
        return enrol(path, raw, clock)
    with closing(connect(path)) as db:
        db.execute("BEGIN IMMEDIATE" if op in ("retire", "reserve") else "BEGIN")
        out = decide(db, op, raw, quotes, clock)
        db.commit()
    if out["status"] == "reserved" and any(clock() >= r["until"] for r in out["cards"]):
        return {"status": "expired"}
    return out


def main(args):
    if args[:1] == ["make"]:
        need(len(args) == 2)
        return pack(sys.stdin.buffer.read(LIMIT + 1), args[1])
    if args[:1] == ["drops"]:
        need(args == ["drops", APPROVE])
        shop, days = parse(sys.stdin.buffer.read(LIMIT + 1))
        return public(shop, days, max(days))["drops.jsonl"]
    if args[:1] == ["reserve"]:
        op, path, board = args
        with Path(board).open("rb") as f:
            raw = f.read(WIRE + 1)
        q = sys.stdin.buffer.read(WIRE + 1)
    else:
        op, path = args
        raw = sys.stdin.buffer.read(WIRE + 1) if op in ("enroll", "scan") else b""
        q = b""
    return encode(apply(path, op, raw, q)) + b"\n"


if __name__ == "__main__":
    try:
        sys.stdout.buffer.write(main(sys.argv[1:]))
    except BAD:
        print("hold", file=sys.stderr)
        raise SystemExit(2)
