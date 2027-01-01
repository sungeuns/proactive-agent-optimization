"""Offline study. One authorized watch per local file, no notification transport."""

import contextlib
import json
import re
import sqlite3
import sys
from pathlib import Path
from xml.etree import ElementTree as ET

MODES = {
    "price": (),
    "start": ("start",),
    "window": ("start", "end"),
    "terms": ("start", "end"),
    "episode": ("episode", "start", "end"),
    "cart": (),
    "once": (),
}
LIMIT = 1_000_000
HEAD = ("version", "store", "channel", "currency", "at")
ROW = ("sku", "price", "active")
SHOW, RESERVE = 3500, 3630


def check(value):
    if not value:
        raise ValueError("Invalid calendar or watch transition")


def fields(d, names):
    check(type(d) is dict and d.keys() == set(names))


def num(n, low=1, high=10**13):
    check(type(n) is int and low <= n <= high)


def name(s):
    check(type(s) is str and re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", s))


def unique(pairs):
    obj = dict(pairs)
    check(len(obj) == len(pairs))
    return obj


def read(raw):
    check(type(raw) is bytes and 0 < len(raw) <= LIMIT)
    return json.loads(raw.decode("utf-8"), object_pairs_hook=unique)


def encode(obj):
    raw = json.dumps(
        obj, separators=(",", ":"), sort_keys=True, allow_nan=False
    ).encode()
    check(len(raw) <= LIMIT)
    return raw


def stamp(obj):
    num(obj["version"], 1, 1)
    name(obj["store"])
    check(obj["channel"] in ("web", "mobile") and obj["currency"] == "KRW")
    num(obj["at"], 1, 4102444800)


def validate(board, mode="episode"):
    fields(board, (*HEAD, "offers"))
    stamp(board)
    items = board["offers"]
    check(type(items) is list and len(items) <= 1000)
    found = set()
    for r in items:
        fields(r, (*ROW, *MODES[mode]))
        name(r["sku"])
        check(r["sku"] not in found)
        found.add(r["sku"])
        num(r["price"])
        check(type(r["active"]) is bool)
        if "start" in r:
            num(r["start"], 1, 4102444800)
            check(not r["active"] or r["start"] <= board["at"])
        if "end" in r:
            num(r["end"], r["start"] + 1, 4102444800)
            check(not r["active"] or r["start"] <= board["at"] < r["end"])
        if "episode" in r:
            name(r["episode"])
    return board


def render(board, kind, mode):
    """Expose only fields available to this comparator."""
    validate(board)
    check(mode in MODES and kind in ("html", "json"))
    cols = (*ROW, *MODES[mode])
    d = {k: board[k] for k in HEAD}
    d["offers"] = [{k: r[k] for k in cols} for r in board["offers"]]
    if kind == "json":
        return encode(d)

    # A strict static fragment. All text was restricted to codes, numbers and booleans.
    def cells(row, keys, tag):
        return "".join(f"<{tag}>{row[k]}</{tag}>" for k in keys)

    rows = "".join("<tr>" + cells(r, cols, "td") + "</tr>" for r in d["offers"])
    head = cells(dict(zip(cols, cols, strict=True)), cols, "th")
    return (
        "<table><caption>"
        + " ".join(str(d[k]) for k in HEAD)
        + "</caption><thead><tr>"
        + head
        + "</tr></thead><tbody>"
        + rows
        + "</tbody></table>"
    ).encode()


def decode(raw, kind, mode):
    check(type(raw) is bytes and 0 < len(raw) <= LIMIT and mode in MODES)
    if kind == "json":
        return validate(read(raw), mode)
    check(
        kind == "html"
        and raw.startswith(b"<table>")
        and b"<!" not in raw
        and b"&" not in raw
        and b"<?" not in raw
    )
    root = ET.fromstring(raw)
    cols = (*ROW, *MODES[mode])
    check(len(root) == 3 and [x.text for x in root[1][0]] == list(cols))
    meta = dict(zip(HEAD, root[0].text.split(), strict=True))
    meta["version"], meta["at"] = int(meta["version"]), int(meta["at"])
    items = []
    for row in root[2]:
        values = dict(zip(cols, [x.text for x in row], strict=True))
        check(values["active"] in ("True", "False"))
        values["active"] = values["active"] == "True"
        for k in ("price", "start", "end"):
            if k in values:
                values[k] = int(values[k])
        items.append(values)
    meta["offers"] = items
    validate(meta, mode)
    # Reconstruct canonical markup to reject stray nodes, attributes, extra content.
    full = {
        **meta,
        "offers": [
            {
                "start": min(meta["at"], r.get("start", 1)),
                "end": 4102444800,
                "episode": "hidden",
                **r,
            }
            for r in items
        ],
    }
    check(raw == render(full, "html", mode))
    return meta


def identity(mode, row, origin=False):
    keys = {
        "price": ["price"],
        "terms": ["price", "start", "end"],
        "start": ["start"],
        "window": ["start", "end"],
        "episode": ["episode"],
        "cart": ["episode"],
        "once": [],
    }
    # The enrolment review predates this experiment.
    if mode == "once":
        return ["known" if origin else "first"]
    return [row[k] for k in keys[mode]]


def context(board):
    return [board[k] for k in ("store", "channel", "currency")]


def pick(board, sku):
    return next((r for r in board["offers"] if r["sku"] == sku), None)


def enroll(board, sku, limit, mode="episode"):
    """The buyer already reviewed this known active episode before arming."""
    validate(board)
    num(limit)
    name(sku)
    row = pick(board, sku)
    check(mode in MODES and row and row["active"])
    return {
        "mode": mode,
        "scope": context(board),
        "sku": sku,
        "limit": limit,
        "reviewed": [identity(mode, row, True)],
        "last": board["at"] * 1000,
        "allowed": True,
        "counter": 0,
        "pending": None,
        "asof": board["at"],
        "row": {k: row[k] for k in (*ROW, *MODES[mode])},
    }


def propose(st, raw, kind, now):
    if not st["allowed"]:
        return {"status": "withdrawn"}
    num(now, st["last"])
    board = decode(raw, kind, st["mode"])
    check(context(board) == st["scope"])
    at = board["at"]
    check(st["asof"] <= at and at * 1000 <= now < at * 1000 + 5000)
    row = pick(board, st["sku"])
    if at == st["asof"]:
        check(st["row"] == row)
    st.update(asof=at, row=row, pending=None, counter=st["counter"] + 1, last=now)
    if not row or not row["active"] or row["price"] > st["limit"]:
        return {"status": "quiet"}
    if "end" in row and now + RESERVE >= row["end"] * 1000:
        return {"status": "late"}
    if st["mode"] != "cart" and identity(st["mode"], row) in st["reviewed"]:
        return {"status": "repeat"}
    st["pending"] = {"ticket": st["counter"], "after": now, "row": row}
    return {"status": "check", "sku": st["sku"], "ticket": st["counter"]}


def checkout(st, ticket, quote, now):
    if not st["allowed"]:
        return {"status": "withdrawn"}
    num(now, st["last"])
    num(ticket)
    pending = st["pending"]
    if not pending or pending["ticket"] != ticket:
        st["last"] = now
        return {"status": "spent"}
    fields(
        quote,
        (
            "store",
            "channel",
            "currency",
            "sku",
            "checked_ms",
            "price",
            "fee",
            "stock",
            "active",
            "end",
            "episode",
        ),
    )
    name(quote["episode"])
    num(quote["checked_ms"])
    num(quote["price"])
    num(quote["fee"], 0)
    num(quote["end"], 1, 4102444800)
    check(type(quote["stock"]) is bool and type(quote["active"]) is bool)
    check(context(quote) == st["scope"] and st["sku"] == quote["sku"])
    st.update(pending=None, last=now)
    public = pending["row"]
    seen = quote["checked_ms"]
    if (
        not pending["after"] <= seen <= now
        or now - seen > 1000
        or now - pending["after"] > 3000
    ):
        return {"status": "stale"}
    if not quote["active"] or not quote["stock"]:
        return {"status": "unavailable"}
    if (
        public["price"] != quote["price"]
        or public.get("episode", quote["episode"]) != quote["episode"]
    ):
        return {"status": "changed"}
    total = quote["price"] + quote["fee"]
    if total > st["limit"]:
        return {"status": "over"}
    stop = min(quote["end"], public.get("end", quote["end"])) * 1000
    if now + RESERVE >= stop:
        return {"status": "late"}
    key = identity(st["mode"], quote if st["mode"] == "cart" else public)
    if key in st["reviewed"]:
        return {"status": "repeat"}
    st["reviewed"].append(key)
    return {
        "sku": st["sku"],
        "status": "local_card",
        "total": total,
        "currency": "KRW",
        "issued_ms": now,
        "duration_ms": SHOW,
        "start_before_ms": min(stop - RESERVE, seen + 1001),
        "remove_by_ms": stop,
    }


def apply(state, op, payload):
    if op == "watch":
        check(state is None)
        fields(payload, ("board", "sku", "limit", "mode"))
        return enroll(**payload), {"status": "watching"}
    check(state is not None)
    if op == "stop":
        fields(payload, ())
        state.update(allowed=False, pending=None)
    if not state["allowed"]:
        return state, {"status": "withdrawn"}
    now = payload["now"]
    num(now, state["last"])
    if op == "check":
        fields(payload, ("body", "kind", "now"))
        check(type(payload["body"]) is str)
        result = propose(state, payload["body"].encode(), payload["kind"], now)
    else:
        check(op == "confirm")
        fields(payload, ("quote", "ticket", "now"))
        result = checkout(state, payload["ticket"], payload["quote"], now)
    state["last"] = now
    return state, result


def step(path, op, payload):
    """Each call reopens a single private, trusted local simulation database."""
    path = Path(path)
    check(not path.is_symlink() and (path.is_file() or op == "watch"))
    with contextlib.closing(sqlite3.connect(path, timeout=5)) as con, con:
        con.execute("BEGIN IMMEDIATE")
        if op == "watch":
            con.execute(
                "CREATE TABLE IF NOT EXISTS watch(id INTEGER PRIMARY KEY, body BLOB NOT NULL)"
            )
        rec = con.execute("SELECT body FROM watch WHERE id=1").fetchone()
        state, result = apply(read(rec[0]) if rec else None, op, payload)
        con.execute("INSERT OR REPLACE INTO watch VALUES(1,?)", (encode(state),))
        return result


def fixture():
    def board(at, episode):
        return {
            "version": 1,
            "store": "shop1",
            "channel": "mobile",
            "currency": "KRW",
            "at": at,
            "offers": [
                {
                    "sku": "P1",
                    "episode": episode,
                    "start": 1780000000,
                    "end": 1780006000,
                    "price": 95000,
                    "active": True,
                }
            ],
        }

    return {
        "before": board(1780000010, "A"),
        "after": board(1780000300, "B"),
        "sku": "P1",
        "limit": 100000,
        "fee": 4000,
        "stock": True,
    }


def trial(obj):
    fields(obj, ("before", "after", "sku", "limit", "fee", "stock"))
    num(obj["fee"], 0)
    check(type(obj["stock"]) is bool)
    old, new, sku = obj["before"], obj["after"], obj["sku"]
    validate(old)
    validate(new)
    check(old["at"] < new["at"] and context(old) == context(new))
    r = pick(new, sku)
    now = new["at"] * 1000 + 10
    output = {}
    for mode in MODES:
        paths = {}
        for kind in ("html", "json"):
            st = enroll(old, sku, obj["limit"], mode)
            raw = render(new, kind, mode)
            request = propose(st, raw, kind, now)
            status = request["status"]
            final = None
            if status == "check":
                q = {k: new[k] for k in ("store", "channel", "currency")}
                q.update(
                    {k: r[k] for k in ("sku", "price", "active", "episode", "end")}
                )
                q.update(checked_ms=now + 100, fee=obj["fee"], stock=obj["stock"])
                final = checkout(st, request["ticket"], q, now + 150)["status"]
            paths[kind] = {
                "check": status,
                "result": final or status,
                "bytes": len(raw),
            }
        check(paths["html"]["result"] == paths["json"]["result"])
        output[mode] = paths
    return {"simulation": True, "sent": False, "orders": False, "modes": output}


def cli(args):
    if args == ["demo"]:
        return trial(fixture())
    if args == ["sample"]:
        return fixture()
    body = read(sys.stdin.buffer.read(LIMIT + 1))
    if args == ["compare"]:
        return trial(body)
    if args == ["validate"]:
        return {"valid": True, "offers": len(validate(body)["offers"]), "sent": False}
    if len(args) == 3 and args[0] == "pack":
        return render(body, args[1], args[2]).decode()
    check(len(args) == 2 and args[0] in ("watch", "check", "confirm", "stop"))
    return step(Path(args[1]), args[0], body)


if __name__ == "__main__":
    try:
        x = cli(sys.argv[1:])
        sys.stdout.write(x if type(x) is str else encode(x).decode() + "\n")
    except (
        ValueError,
        TypeError,
        AttributeError,
        KeyError,
        IndexError,
        ET.ParseError,
        RecursionError,
        OSError,
        sqlite3.Error,
    ):
        sys.exit("Invalid calendar, command, or local state.")
