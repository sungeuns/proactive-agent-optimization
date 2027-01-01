"""One consented, offline, threshold watch. Never contacts a shop or user."""

import json
import re
from contextlib import closing
from pathlib import Path

if __package__:
    from . import lantern_bell as core
else:
    import lantern_bell as core

check = core.check
fields = core.cart.fields
number = core.number
MODES = ("plain", "current", "two", "peaks")
BEGIN = b'<script type="application/json" id="ow-history">'
END = b"</script>\n"
TAIL = b"</body></html>\n"


def series_ok(series):
    return type(series) is str and re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]{0,47}", series)


def decode(raw):
    try:
        return json.loads(raw.decode("ascii"), object_pairs_hook=core.cart.unique)
    except RecursionError as exc:
        raise ValueError("Excessive nesting") from exc


def parse(raw, identity, mode):
    shop, series, pid, sku = identity
    check(core.valid(shop) and series_ok(series) and number(pid) and core.valid(sku))
    check(type(raw) is bytes and 0 < len(raw) <= 4096 and mode in MODES)
    if mode == "plain":
        return core.cart.read_card(raw, sku), None
    stem, marker, tail = raw.partition(BEGIN)
    check(marker and tail.endswith(END + TAIL))
    current = core.cart.read_card(stem + TAIL, sku)
    body = tail[: -len(END + TAIL)]
    msg = decode(body)
    fields(msg, "v series id sku rev unit fee mode cut prior")
    check(json.dumps(msg, separators=(",", ":")).encode() == body)
    check(type(msg["v"]) is int and msg["v"] == 1 and mode == msg["mode"])
    check(
        msg["series"] == series
        and number(msg["id"])
        and msg["id"] == pid
        and msg["sku"] == sku
    )
    check(
        number(msg["unit"])
        and number(msg["fee"], 0)
        and [msg["unit"], msg["fee"]] == [current["unit"], current["shipping"]]
    )
    rev = msg["rev"]
    last = msg["cut"]
    rows = msg["prior"]
    check(number(rev) and number(last, 0) and last < rev)
    check(
        type(rows) is list and len(rows) <= {"current": 0, "two": 2, "peaks": 8}[mode]
    )
    if mode == "current":
        check(last == rev - 1)
    if mode == "two" and last:
        check(len(rows) == 2)
    prev = None
    for pair in rows:
        check(type(pair) is list and len(pair) == 2)
        stamp, total = pair
        check(number(stamp) and last < stamp < rev and number(total) and total != prev)
        if mode == "peaks":
            check(
                stamp > 1
                and total > current["total"]
                and (prev is None or total < prev)
            )
        prev, last = total, stamp
    check(prev != current["total"])
    return current, msg


def start(path, identity, budget, mode):
    check(type(identity) is list and len(identity) == 4 and mode in MODES)
    shop, series, pid, sku = identity
    check(
        core.valid(shop)
        and series_ok(series)
        and number(pid)
        and core.valid(sku)
        and number(budget)
    )
    core.initial(path, shop, {sku: budget})
    with closing(core.connect(path, shop)) as db, db:
        db.execute("CREATE TABLE binding(series TEXT,id INTEGER,mode TEXT)")
        db.execute("INSERT INTO binding VALUES(?,?,?)", (series, pid, mode))


def state(db, shop):
    watch = db.execute("SELECT * FROM watch").fetchall()
    check(len(watch) == 1)
    sku, budget, inside, waiting = watch[0]
    ((series, pid, mode),) = db.execute("SELECT * FROM binding").fetchall()
    seq, raw = db.execute("SELECT seq,raw FROM source").fetchone()
    check(number(budget) and number(seq, 0) and inside in (0, 1) and waiting in (0, 1))
    check((seq == 0) == (raw is None) and waiting <= inside)
    return [shop, series, pid, sku], mode, seq, raw, budget, inside, waiting


def observe(path, shop, seq, raw, *, every=False):
    with closing(core.connect(path, shop)) as db, db:
        identity, mode, old, body, budget, inside, waiting = state(db, shop)
        check(number(seq) and seq > old)
        current, msg = parse(raw, identity, mode)
        proof = None
        incomplete = mode == "plain"
        if body is not None:
            previous, earlier = parse(body, identity, mode)
            check(inside == int(previous["total"] <= budget))
            if msg:
                last = earlier["rev"]
                check(msg["rev"] > last or (msg["rev"] == last and body == raw))
                check(msg["cut"] >= earlier["cut"])
                incomplete = msg["cut"] > last
                for stamp, total in msg["prior"]:
                    if stamp == last:
                        check(total == previous["total"])
                    if stamp > last and total > budget:
                        proof = stamp
        fits = current["total"] <= budget
        if not old:
            status = "baseline"
        elif not fits:
            status = "outside"
        elif not inside:
            status = "entered"
        elif proof is not None:
            status = "returned"
        elif waiting:
            status = "retry"
        elif every:
            status = "every"
        else:
            status = "unknown" if incomplete else "inside"
        pending = status in ("entered", "returned", "retry", "every")
        db.execute("UPDATE source SET seq=?, raw=?", (seq, raw))
        db.execute("UPDATE watch SET inside=?,pending=?", (int(fits), int(pending)))
        return {
            "status": status,
            "check": pending,
            "total": current["total"],
            "rev": msg["rev"] if msg else None,
            "above": proof,
        }


def confirm(path, shop, seq, receipt):
    fields(receipt, "shop seq cart")
    check(
        receipt["shop"] == shop
        and number(receipt["seq"])
        and receipt["seq"] == seq
        and number(seq)
    )
    actual = core.cart.receipt(receipt["cart"])
    with closing(core.connect(path, shop)) as db, db:
        identity, mode, old, body, budget, inside, waiting = state(db, shop)
        check(
            seq == old and inside and waiting and receipt["cart"]["id"] == identity[2]
        )
        current, _ = parse(body, identity, mode)
        check(
            current["total"] <= budget
            and all(actual[k] == v for k, v in current.items())
        )
        check(db.execute("UPDATE watch SET pending=0 WHERE pending=1").rowcount == 1)
        return {"sku": current["sku"], "matched_krw": current["total"]}


def stop(path, shop):
    with closing(core.connect(path, shop)) as db, db:
        state(db, shop)
        db.execute("DELETE FROM watch")
        db.execute("DELETE FROM binding")
        db.execute("UPDATE source SET raw=NULL")


def read(path):
    check(isinstance(path, Path) and path.is_file() and not path.is_symlink())
    with path.open("rb") as source:
        raw = source.read(16385)
    check(0 < len(raw) <= 16384)
    return raw
