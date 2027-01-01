"""Private single-watch lab. All device timestamps are supplied in milliseconds.
The current public Pages cursor is in seconds. No network, orders or OS notifications.
"""

import os
import secrets
import sqlite3
import sys
import tempfile
from contextlib import closing
from pathlib import Path

from optional import lantern_latch_pulse_gap_window_overlap_shop_gate as gate
from tools import offerwatch_catch_ring as ring
from tools.lantern_latch_pulse_gap_window_overlap_run import (
    AGE,
    begin,
    connect,
    decode,
    encode,
    name,
    need,
    positive,
    view,
)

VERSION = "offerwatch-finish-1"
LIMIT = ring.MAX_STATE + 2048
WINDOW = 5000
RESERVE = 3630
VISIBLE = 3500
FRESH = 1600
CLOCK_LIMIT = 9_999_999_999_999
TERMINAL = ring.TERMINAL | {"empty", "late", "stale", "cart", "changed", "invalid"}
KEYS = ("series", "sku", "cap", "stop")


def ms(value):
    positive(value, CLOCK_LIMIT)


def close(status):
    need(status in TERMINAL)
    return {"closed": status}, view(status)


def deadline(record):
    return min(
        record["saved"] + WINDOW,
        record["sale"],
        record["watch"]["stop"] * 1000,
        (record["ticket"]["over_at"] + AGE) * 1000,
    )


def pack(record):
    if "closed" in record:
        need(record == {"closed": record["closed"]} and record["closed"] in TERMINAL)
    elif "armed" in record:
        need(set(record) == {"armed", "clock", "watch"})
        ms(record["armed"])
        ms(record["clock"])
        need(
            record["armed"]
            <= record["clock"]
            < ring.pages.watch_config(record["watch"])["stop"] * 1000
        )
    elif "active" in record:
        need(set(record) == {"active", "clock", "known"})
        ms(record["clock"])
        ms(record["known"])
        active = record["active"]
        ring.pack(active)
        need(
            "closed" not in active
            and active["latest"] * 1000 <= record["known"] <= record["clock"]
            and active["reader"]["inner"]["clock"] == record["clock"] // 1000
        )
    else:
        need(
            set(record)
            == {
                "checked",
                "saved",
                "sale",
                "watch",
                "ticket",
                "request",
                "clock",
                "stamp",
            }
        )
        for key in ("saved", "sale", "checked", "clock"):
            ms(record[key])
        user = ring.pages.watch_config(record["watch"])
        name(record["stamp"], r"[0-9a-f]{64}")
        name(record["request"], r"[0-9a-f]{32}")
        ticket = record["ticket"]
        need(type(ticket) is dict)
        high = ticket["over_at"]
        positive(high)
        positive(ticket["total"], user["cap"])
        need(high < record["saved"] // 1000)
        need(
            encode(ticket)
            == encode(
                view(
                    "review",
                    observed=record["saved"] // 1000,
                    over_at=high,
                    total=ticket["total"],
                )
            )
        )
        need(
            record["saved"]
            <= record["checked"]
            <= record["clock"]
            < deadline(record) - RESERVE
        )
    body = encode(record)
    need(len(body) <= LIMIT)
    return body


def device(record, now, info):
    """A valid, bound cart response finishes a single attempt. A changed amount
    is terminal even if still within budget. A stale request cannot seize it."""
    need(
        type(info) is dict
        and set(info) == {"request", "series", "saved", "sale", "consent", "cart"}
    )
    need(info["request"] == record["request"])
    if info["consent"] is not True:
        return close("withdrawn")
    watch = record["watch"]
    ms(info["saved"])
    ms(info["sale"])
    if (info["saved"], info["sale"], info["series"]) != (
        record["saved"],
        record["sale"],
        watch["series"],
    ):
        return close("changed")
    cart = info["cart"]
    if (
        type(cart) is not dict
        or type(cart.get("at")) is not int
        or cart["at"] < record["checked"]
    ):
        return close("cart")
    limit = deadline(record)
    ticket = record["ticket"]
    code = gate.check(
        ticket,
        cart,
        sku=watch["sku"],
        cap=watch["cap"],
        observed=record["saved"] // 1000,
        sale=record["sale"],
        firm=limit,
        now=now,
        consent=True,
    )
    if code != "ready":
        return close(code)
    # A slow handoff must not turn a timely check into an expired card.
    before = min(limit - RESERVE, cart["at"] + FRESH)
    need(now < before)
    return {"closed": "spent"}, view(
        "local_card",
        sku=watch["sku"],
        total=ticket["total"],
        currency="KRW",
        issued_ms=now,
        start_before_ms=before,
        duration_ms=VISIBLE,
        remove_by_ms=limit,
    )


def register(watch, now, latest, body):
    """Bootstrap a pre-existing journal at receipt time. Never claim old drops."""
    positive(latest)
    need(type(body) is str and 0 < len(body) <= ring.follow.MAX_FILE)
    active = None
    for end, line, _ in ring.follow.journal(
        body.encode("ascii"), watch["series"], latest
    ):
        active, result = ring.step(
            active, watch, ["hint", now // 1000, end, line.decode("ascii")]
        )
        need(result == view("waiting"))
    return {"active": active, "clock": now, "known": now}, result


def step(old, event, watch=None):
    """Host call, serial on one DB. The checkout must start after verify returns."""
    need(type(event) is list and event)
    op = event[0]
    if old and "closed" in old:
        return close(old["closed"])
    if op == "withdraw":
        need(old and len(event) == 1)
        return close("withdrawn")
    need(len(event) >= 2)
    now = event[1]
    ms(now)
    if old:
        need(watch is None and now >= old["clock"])
        if "armed" in old:
            watch = old["watch"]
            if now >= watch["stop"] * 1000:
                return close("expired")
            if op == "status" and len(event) == 2:
                return old | {"clock": now}, view("armed")
            need(op == "hint" and len(event) == 4)
            latest, line = event[2:]
            positive(latest)
            need(latest <= now // 1000)
            # Only count an opening observation from a full second after
            # enrollment. The host cannot backdate the stored enrollment.
            start = max((old["armed"] + 999) // 1000, latest)
            if start > now // 1000:
                return old | {"clock": now}, view("armed")
            initial, _ = ring.step(None, watch, ["hint", start, latest, line])
            current, reply = ring.step(initial, watch, ["status", now // 1000, latest])
            return {"active": current, "clock": now, "known": now}, reply
        if "active" not in old:
            if now >= old["watch"]["stop"] * 1000:
                return close("expired")
            if now + RESERVE >= deadline(old):
                return close("late")
            if op == "finish":
                need(len(event) == 3)
                return device(old, now, event[2])
            if op == "hint":
                need(len(event) == 4)
                latest, line = event[2:]
                positive(latest)
                need(type(line) is str and 0 < len(line) <= ring.LIMIT)
                if (
                    latest != old["saved"] // 1000
                    or ring.follow.stamp(line.encode("ascii")) != old["stamp"]
                ):
                    return close("changed")
                return old | {"clock": now}, view("pending")
            need(op == "status" and len(event) == 2)
            return old | {"clock": now}, view("pending")
        active = old["active"]
        user = active["reader"]["inner"]["user"]
        watch = {k: user[k] for k in KEYS}
    else:
        need(watch is not None)
        ring.pages.watch_config(watch)
        if op == "arm":
            need(len(event) == 2 and now < watch["stop"] * 1000)
            return {"armed": now, "watch": watch, "clock": now}, view("armed")
        if op == "register":
            need(len(event) == 4)
            return register(watch, now, *event[2:])
        need(op == "hint")
        active = None
    if op == "verify":
        need(active and len(event) == 6)
        saved, sale, consent, journal = event[2:]
        if consent is not True:
            return close("withdrawn")
        ms(saved)
        ms(sale)
        need(saved <= now)
        if saved // 1000 == active["latest"] and saved > old["known"]:
            return close("changed")
        _, ticket = ring.step(
            active, watch, ["check", now // 1000, saved // 1000, journal]
        )
        if ticket["status"] != "review":
            return close(ticket["status"])
        record = {
            "checked": now,
            "clock": now,
            "saved": saved,
            "sale": sale,
            "watch": watch,
            "ticket": ticket,
            "request": secrets.token_hex(16),
            "stamp": ring.follow.stamp(
                journal.rstrip("\n").rsplit("\n", 1)[-1].encode("ascii")
            ),
        }
        if deadline(record) <= now + RESERVE:
            return close("late")
        return record, view(
            "checkout",
            request=record["request"],
            sku=watch["sku"],
            series=watch["series"],
            saved=saved,
            sale=sale,
            start_before_ms=deadline(record) - RESERVE,
        )
    if op == "status":
        need(active and len(event) == 2)
        event = ["status", now, active["latest"]]
    need(op in ("hint", "claim", "status"))
    next_state, result = ring.step(active, watch, [op, now // 1000, *event[2:]])
    if "closed" in next_state:
        return close(next_state["closed"])
    if op == "status" and next_state["claimed"] is not None and result == view("spent"):
        result = view("claimed")
    known = old["known"] if active and active["latest"] == next_state["latest"] else now
    return {"active": next_state, "clock": now, "known": known}, result


def handle(path, event, watch=None):
    """Initialize by linking a complete private DB. Consume under BEGIN IMMEDIATE."""
    path = Path(path).absolute()
    need(path == path.resolve())
    if watch is not None:
        state, reply = step(None, event, watch)
        with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
            new = Path(tmp) / "local.db"
            os.close(os.open(new, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
            with closing(connect(new)) as db, db:
                begin(db)
                db.execute(
                    "CREATE TABLE device(version TEXT PRIMARY KEY,state BLOB NOT NULL)"
                )
                db.execute("INSERT INTO device VALUES(?,?)", (VERSION, pack(state)))
            os.link(new, path)
        return reply
    ring.follow.inbox.private(path)
    with closing(connect(path)) as db, db:
        begin(db)
        rows = db.execute(
            "SELECT version,CASE WHEN length(state)<=? THEN state END FROM device LIMIT 2",
            (LIMIT,),
        ).fetchall()
        need(len(rows) == 1 and rows[0][0] == VERSION)
        raw = rows[0][1]
        need(type(raw) is bytes)
        prior = decode(raw)
        need(pack(prior) == raw)
        state, reply = step(prior, event)
        blob = pack(state)
        if blob != raw:
            need(
                db.execute(
                    "UPDATE device SET state=? WHERE version=?", (blob, VERSION)
                ).rowcount
                == 1
            )
    return reply


def sample():
    """A synthetic activation and an exact repeat from separate transactions."""
    watch = {"series": "Store", "sku": "BOOK", "stop": 500, "cap": 100000}
    rows = [[100, {"BOOK": 120000, "PEN": 2000}], [110, {"BOOK": 99000, "PEN": 2000}]]
    lines = [ring.pages.publish("Store", data).decode() for data in (rows[:1], rows)]
    with tempfile.TemporaryDirectory() as d:
        path = Path(d).resolve() / "demo.db"
        reports = [handle(path, ["hint", 100100, 100, lines[0]], watch)]
        for event in [
            ["hint", 110280, 110, lines[1]],
            ["claim", 110300, 110],
            ["verify", 110400, 110100, 119000, True, "\n".join(lines) + "\n"],
        ]:
            reports.append(handle(path, event))
        info = {
            "request": reports[-1]["request"],
            "series": "Store",
            "saved": 110100,
            "sale": 119000,
            "consent": True,
            "cart": {
                "sku": "BOOK",
                "currency": "KRW",
                "quantity": 1,
                "stock": True,
                "unit": 95000,
                "fee": 4000,
                "total": 99000,
                "at": 110420,
                "end": 110880,
                "until": 119000,
            },
        }
        card = handle(path, ["finish", 110900, info])
        repeat = handle(path, ["finish", 110901, info])
        return {
            "steps": [entry["status"] for entry in reports],
            "card": card,
            "repeat": repeat["status"],
        }


def number(value):
    name(value, r"[1-9][0-9]{0,12}")
    return int(value)


def read(bound):
    body = sys.stdin.buffer.read(bound + 1)
    need(0 < len(body) <= bound)
    return body


def command(args):
    if args == ["demo"]:
        return sample()
    if args[:1] == ["publish"]:
        _, series = args
        tables = decode(read(ring.follow.MAX_FILE))
        need(type(tables) is list and 1 <= len(tables) <= ring.follow.MAX_LINES)
        lines = [
            ring.pages.publish(series, tables[max(i - 1, 0) : i + 1])
            for i in range(len(tables))
        ]
        body = b"\n".join(lines) + b"\n"
        need(len(body) <= ring.follow.MAX_FILE)
        return body
    op, path, *args = args
    if op == "withdraw":
        need(not args)
        return handle(path, [op])
    if op in ("finish", "status"):
        (now,) = args
        return handle(
            path, [op, number(now)] + ([decode(read(4096))] if op == "finish" else [])
        )
    if op == "verify":
        saved, sale, now, consent = args
        need(consent in ("yes", "no"))
        return handle(
            path,
            [
                op,
                number(now),
                number(saved),
                number(sale),
                consent == "yes",
                read(ring.follow.MAX_FILE).decode("ascii") if consent == "yes" else "",
            ],
        )
    watch = None
    if op in ("init", "arm", "register"):
        cfg, *args = args
        cfg = Path(cfg).absolute()
        ring.follow.inbox.private(cfg)
        with cfg.open("rb") as f:
            raw = f.read(4097)
        need(len(raw) <= 4096)
        watch = decode(raw)
        ring.pages.watch_config(watch)
        if op == "arm":
            (now,) = args
            return handle(path, ["arm", number(now)], watch)
        if op == "register":
            at, now = args
            return handle(
                path,
                [
                    "register",
                    number(now),
                    number(at),
                    read(ring.follow.MAX_FILE).decode("ascii"),
                ],
                watch,
            )
        op = "hint"
    need(op in ("hint", "claim"))
    at, now = args
    return handle(
        path,
        [op, number(now), number(at)]
        + (
            [read(ring.LIMIT + 1).removesuffix(b"\n").decode("ascii")]
            if op == "hint"
            else []
        ),
        watch,
    )


def run():
    if sys.argv[1:2] == ["mcp"]:
        from tools import offerwatch_catch_finish_mcp

        offerwatch_catch_finish_mcp.run(sys.argv[2:])
        return
    try:
        answer = command(sys.argv[1:])
        sys.stdout.buffer.write(
            answer if type(answer) is bytes else encode(answer) + b"\n"
        )
    except (
        ValueError,
        OSError,
        TypeError,
        KeyError,
        sqlite3.Error,
        RecursionError,
        OverflowError,
    ):
        print("hold", file=sys.stderr)
        raise SystemExit(2) from None


if __name__ == "__main__":
    run()
