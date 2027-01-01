"""One fixed merchant source, a private local watch, and an optional published summary."""

import argparse
import http.client
import json
import os
import sqlite3
import sys
import time
import uuid
from contextlib import closing
from pathlib import Path

from . import offerwatch_renew_firstdesk as desk
from . import offerwatch_renew_firstdesk_cart as cart
from . import offerwatch_renew_firstdesk_source as source

need, public = desk.need, desk.public
DEMO = "examples/renew-firstdesk/products.json"


def now():
    return time.time_ns() // 1000000


def demo():
    if getattr(__loader__, "archive", None):
        import zipfile

        with zipfile.ZipFile(__loader__.archive) as z:
            raw = z.read(DEMO)
    else:
        raw = (Path(__file__).resolve().parents[1] / DEMO).read_bytes()
    return public.catalog.single.loads(raw.decode())


def settings(args):
    ids = sorted(args.include or [])
    need(not ids or args.store)
    if args.store:
        origin = "https://" + source.origin(args.store)
    else:
        need(args.file.is_file() and not args.file.is_symlink())
        origin = str(args.file.resolve())
    desk.number(args.fee, 10**9, 0)
    desk.number(args.until, 4102444801)
    desk.label(args.shop)
    if args.sku is not None:
        desk.label(args.sku)
        desk.number(args.limit, 2 * 10**9)
    else:
        need(args.limit is None)
    return {
        "shop": args.shop,
        "origin": origin,
        "include": ids,
        "until": args.until,
        "fee": args.fee,
        "sku": args.sku,
        "limit": args.limit,
        "intent": args.intent,
        "status": "open",
        "ticket": uuid.uuid4().hex,
    }


def fetch(config):
    name = config["origin"]
    if name.startswith("https://"):
        return source.fetch(name, config["include"])
    return source.read_file(name)


def open_db(path):
    need(path.is_file() and not path.is_symlink() and path.stat().st_nlink == 1)
    return sqlite3.connect(path, timeout=2)


def save(db, cfg):
    db.execute("UPDATE local_watch SET config=? WHERE id=1", (json.dumps(cfg),))


def load(db):
    row = db.execute("SELECT config FROM local_watch WHERE id=1").fetchone()
    need(row is not None)
    return json.loads(row[0])


def create(path, cfg, reader=fetch, clock=now):
    need(clock() < cfg["until"] * 1000 and not path.exists())
    rows = reader(cfg)
    t = clock()
    state = desk.project(
        None, cfg["shop"], rows, cfg["fee"], t // 1000, cfg["until"], t
    )
    if cfg["sku"] is not None:
        need(
            any(
                h["sku"] == cfg["sku"] and h["stock"] == "in"
                for h in state["page"]["items"]
            )
        )
    # Reserve a new private database. Existing files never become new watches.
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    os.close(fd)
    with closing(open_db(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "CREATE TABLE local_watch(id INTEGER PRIMARY KEY,config TEXT NOT NULL,anchor TEXT NOT NULL)"
        )
        db.execute(
            "INSERT INTO local_watch VALUES(1,?,?)",
            (json.dumps(cfg), json.dumps(state)),
        )
        desk.read_db(db)
        db.execute("INSERT INTO desk VALUES(1,?)", (json.dumps(state),))
    return describe(cfg, state, None)


def describe(cfg, state, reason):
    page = state["page"]
    status = cfg["status"]
    if status == "open":
        status = "check_cart" if reason else "observing"
    result = {
        "action": status,
        "edition": page["edition"][0],
        "products": len(state["ids"]),
        "observed_ms": state["seen"],
    }
    if reason:
        h = next(v for v in page["items"] if v["sku"] == cfg["sku"])
        result.update(
            sku=cfg["sku"],
            reason=reason,
            total=public.amount(h["now"]),
            before=cfg["until"],
        )
    return result


def run(path, fee=None, reader=fetch, clock=now):
    with closing(open_db(path)) as db:
        cfg = load(db)
        if cfg["status"] != "open":
            return {"action": cfg["status"]}
        if clock() >= cfg["until"] * 1000:
            return {"action": "expired"}
        prior = desk.read_db(db)
        rows = reader(cfg)
        t = clock()
        with db:
            db.execute("BEGIN IMMEDIATE")
            need(cfg == load(db) and prior == desk.read_db(db))
            if fee is not None:
                cfg["fee"] = desk.number(fee, 10**9, 0)
            state = desk.project(
                prior, cfg["shop"], rows, cfg["fee"], t // 1000, cfg["until"], t
            )
            anchor = json.loads(
                db.execute("SELECT anchor FROM local_watch WHERE id=1").fetchone()[0]
            )
            reason = (
                desk.select(
                    anchor, state, cfg["sku"], cfg["limit"], cfg["intent"], "proof", t
                )
                if cfg["sku"]
                else None
            )
            db.execute("UPDATE desk SET state=? WHERE id=1", (json.dumps(state),))
            save(db, cfg)
        return describe(cfg, state, reason)


def cancel(path):
    with closing(open_db(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        cfg = load(db)
        need(cfg["status"] == "open")
        cfg["status"] = "cancelled"
        save(db, cfg)
    return {"action": "cancelled"}


def review(path, ask, reader=fetch, clock=now):
    """Host must acquire a fresh authenticated cart after the private prompt.
    The host stores receipts by ticket and implements idempotent local displays.
    """
    with closing(open_db(path)) as db:
        config = load(db)
        if config["status"] != "open":
            return {"action": config["status"]}
        if "pending" in config:
            receipt = ask("lookup", {"ticket": config["ticket"]})
            if receipt is not None:
                return acknowledge(path, config, receipt, clock())
    result = run(path, reader=reader, clock=clock)
    if result["action"] != "check_cart":
        return result
    with closing(open_db(path)) as db:
        cfg = load(db)
        state = desk.read_db(db)
        need(
            cfg["status"] == "open"
            and state["seen"] == result["observed_ms"]
            and state["page"]["edition"][0] == result["edition"]
        )
        sku = cfg["sku"]
        raw = ask("cart", {"shop": cfg["shop"], "sku": sku, "id": state["ids"][sku]})
        received = clock()
        quote = cart.confirm(raw, state, sku, cfg["limit"], received, clock())
        need(quote["total"] == result["total"])
        pending = quote | {
            "reason": result["reason"],
            "ticket": cfg["ticket"],
            "start": clock(),
        }
        with db:
            db.execute("BEGIN IMMEDIATE")
            need(cfg == load(db) and state == desk.read_db(db))
            cfg["pending"] = pending
            save(db, cfg)
        need(clock() < quote["before_ms"] and cfg == load(db))
        answer = ask("show", pending.copy())
    return (
        {"action": "pending"}
        if answer is None
        else acknowledge(path, cfg, answer, clock())
    )


def acknowledge(path, config, receipt, t):
    p = config["pending"]
    need(
        type(receipt) is dict
        and set(receipt) == {"ticket", "sku", "reason", "total", "seq", "shown_ms"}
    )
    need(all(p[k] == v for k, v in receipt.items() if k != "shown_ms"))
    need(desk.number(receipt["total"], 2 * 10**9) and desk.number(receipt["seq"], 129))
    shown = desk.number(receipt["shown_ms"], 10**13)
    need(p["start"] <= shown <= t and shown < p["before_ms"])
    with closing(open_db(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        need(load(db) == config)
        config["status"] = "done"
        config.pop("pending")
        save(db, config)
    return {
        "action": "done",
        "sku": p["sku"],
        "reason": p["reason"],
        "total": p["total"],
    }


def wire(op, data):
    print(json.dumps({"request": op, "data": data}), flush=True)
    raw = sys.stdin.buffer.readline(262145)
    need(raw.endswith(b"\n") and len(raw) <= 262144)
    if op == "cart":
        return raw
    return public.catalog.single.loads(raw.decode())


def publish(path, mode, clock=now):
    with closing(open_db(path)) as db:
        cfg = load(db)
        need(
            cfg["sku"] is None
            and cfg["status"] == "open"
            and clock() < cfg["until"] * 1000
        )
        state = desk.read_db(db)
        return public.text(state["page"], mode)


def dispatch(args):
    op = args.op
    if op == "sample":
        sys.stdout.buffer.write(
            json.dumps(
                demo()[args.edition - 1], ensure_ascii=False, separators=(",", ":")
            ).encode()
        )
        return
    if op == "demo":
        return desk.compare(
            demo(),
            5000,
            1900000120,
            [1900000000, 1900000010, 1900000020, 1900000030],
            args.limit,
            args.intent,
        )
    path = args.db
    if op == "start":
        return create(path, settings(args))
    if op == "cancel":
        return cancel(path)
    if op == "export":
        sys.stdout.buffer.write(publish(path, args.mode).encode())
        return
    if op == "step":
        return run(path, args.fee)
    if op == "review":
        return review(path, wire)
    if op == "follow":
        desk.number(args.interval, 86401)
        desk.number(args.rounds, 100001)
        for i in range(args.rounds):
            if i:
                time.sleep(args.interval)
            result = run(path)
            print(json.dumps(result), flush=True)
            if result["action"] != "observing":
                break
        return
    raise ValueError


def main():
    if sys.argv[1:2] == ["mcp"]:
        from . import offerwatch_renew_firststock_mcp as mcp

        sys.argv.pop(1)
        return mcp.main()
    p = argparse.ArgumentParser(description=__doc__)
    commands = p.add_subparsers(dest="op")
    for cmd in (
        "sample",
        "demo",
        "start",
        "step",
        "follow",
        "review",
        "cancel",
        "export",
    ):
        c = commands.add_parser(cmd)
        if cmd not in ("sample", "demo"):
            c.add_argument("--db", type=Path, required=True)
        if cmd in ("demo", "start"):
            c.add_argument(
                "--limit", type=int, default=100000 if cmd == "demo" else None
            )
            c.add_argument("--intent", choices=public.INTENT, default="either")
        if cmd == "sample":
            c.add_argument("--edition", type=int, choices=range(1, 5), required=True)
        elif cmd == "start":
            g = c.add_mutually_exclusive_group(required=True)
            g.add_argument("--file", type=Path)
            g.add_argument("--store")
            c.add_argument("--include", nargs="+", type=int)
            c.add_argument("--shop", required=True)
            c.add_argument("--until", type=int, required=True)
            c.add_argument("--fee", type=int, required=True)
            c.add_argument("--sku")
        elif cmd == "step":
            c.add_argument("--fee", type=int)
        elif cmd == "follow":
            c.add_argument("--interval", type=int, default=300)
            c.add_argument("--rounds", type=int, default=12)
        elif cmd == "export":
            c.add_argument(
                "--mode", choices=("html", "json", "proof", "price"), default="proof"
            )
    args = p.parse_args(sys.argv[1:] or ["demo"])
    try:
        result = dispatch(args)
        if result:
            print(json.dumps(result, indent=None if args.op == "review" else 2))
    except (
        OSError,
        KeyError,
        RecursionError,
        TypeError,
        ValueError,
        IndexError,
        StopIteration,
        sqlite3.Error,
        http.client.HTTPException,
    ):
        print(
            '{"action":"hold","error":"check source, clock, watch and terms"}',
            file=sys.stderr,
        )
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
