"""One opt-in watch with no prior personal prices. Local MCP and dry-run claims."""

import argparse
import json
import os
import sys
import tempfile
from datetime import date
from pathlib import Path

from tools import offerwatch_renew_arrival as a
from tools import offerwatch_renew_roster as db
from tools.offerwatch_renew_reprice import update
from tools.offerwatch_renew_reprice_duration import duration

need = a.need
now = db.w.now
ERRORS = db.ERRORS + (RecursionError,)
PENDING = b"pending"
FILE = "independent.json"


def load(path, private=False):
    path = Path(path).absolute()
    before = db.signature(path, private)
    need(0 < before[2] <= 4096)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        need(db.rpc.signature(os.fstat(fd)) == before)
        data = stream.read(4097)
        need(
            len(data) == before[2]
            and db.rpc.signature(os.fstat(fd)) == db.signature(path, private) == before
        )
    return data


def enroll(path, watch, *, consent, include):
    need(consent is True and include is True)
    key, cap, minimum = a.watch(watch)
    with db.device(path, create=True) as d:
        d.update(
            profile="roster-1",
            kind="arrival-1",
            scope=key,
            cap=cap,
            minimum=minimum,
            active=True,
            include=True,
            created=now(),
            claimed=-1,
        )
    return {"status": "watching"}


def revoke(path):
    with db.device(path) as d:
        need(d["kind"] == "arrival-1")
        d["active"] = False
    return {"status": "revoked"}


def decide(d, sale, record, t):
    need(d["kind"] == "arrival-1" and type(t) is int and t >= d["created"])
    if not (d["active"] is True and d["include"] is True):
        return "revoked", None
    if record == PENDING or sale == PENDING:
        return "pending", None
    row = a.decode(sale)
    ref = a.archive(record)
    day = t // a.DAY
    end = min(row[5], row[4] + 30001, (day + 1) * a.DAY)
    if row[4] // a.DAY != day or not row[4] <= t < end or duration(end, t) is None:
        return "expired", None
    if d["claimed"] >= day:
        return "consumed", None
    result = a.compare(row, ref, d["scope"], d["cap"], d["minimum"], consent=True)
    if result != "candidate":
        return result, None
    return result, {"sku": row[1], "revision": row[3], "total": row[7], "until": end}


def paths(dbpath, offer):
    dbpath = db.w.safe_path(dbpath)
    src = Path(offer).absolute()
    trusted = dbpath.parent / FILE
    need(len({dbpath, src, trusted}) == 3)
    return src, trusted


def resolve(dbpath, offer, bill=None):
    src, trusted = paths(dbpath, offer)
    with db.device(dbpath) as d:
        stamps = (db.signature(src), db.signature(trusted, True))
        sale, record = load(src), load(trusted, True)
        t = now()
        reason, item = decide(d, sale, record, t)
        if item is None:
            return {"status": reason, "items": []}
        need(stamps == (db.signature(src), db.signature(trusted, True)))
        if bill is None:
            return {"status": "check", "items": [item]}
        row = a.decode(sale)
        key = a.cart(bill)
        if not (
            key[:4] == row[:4]
            and key[4] >= max(row[4], d["created"])
            and key[4] <= t
            and key[5] == item["total"]
            and key[6] == 1
        ):
            return {"status": "cart", "items": []}
        last = now()
        need(t <= last and stamps == (db.signature(src), db.signature(trusted, True)))
        if duration(item["until"], last) is None:
            return {"status": "expired", "items": []}
        d["claimed"] = last // a.DAY
        return {"status": "claimed", "items": [item]}


class Session(db.Session):
    """A change in any of the three files invalidates the last private result."""

    def stamps(self):
        left, right = paths(self.db, self.path)
        return (
            (db.signature(left), db.signature(right, True)),
            db.signature(self.db, True),
        )

    def query(self):
        data = resolve(self.db, self.path)
        items = data["items"]
        self.expiry = items[0]["until"] - 1419 if items else None
        return db.p.pack({"status": "check" if items else "empty", "items": items})

    def handle(self, request):
        result = super().handle(request)
        if result and "result" in result:
            envelope = result["result"]
            info = {"name": "offerwatch-arrival", "version": "0.1.0"}
            if "serverInfo" in envelope:
                envelope["serverInfo"] = info
            if "_meta" in envelope:
                envelope["_meta"][db.rpc.PREFIX + "serverInfo"] = info
        return result


def demo():
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp).resolve()
        dbfile = home / "watch.db"
        offer = home / "notice"
        t = now()
        key = ["Demo", "RP-01", "63122"]
        past = [105000, 105000, 104000, 104000, 105000, 105000, 105000]
        item = a.public(key, past + [100000], 9, t, t + 25000)
        update(offer, a.encode(item, "html"))
        update(home / FILE, PENDING)
        enroll(
            dbfile,
            (a.WATCH + "\nDemo,RP-01,63122,100000,5000\n").encode(),
            consent=True,
            include=True,
        )
        steps = [resolve(dbfile, offer)["status"]]
        for samples in (past[:6] + [None], past):
            update(home / FILE, a.history(key, samples, t // a.DAY, compact=True))
            steps.append(resolve(dbfile, offer)["status"])
        update(offer, a.encode(item, "json"))
        bill = (a.CART + f"\nDemo,RP-01,63122,9,{now()},100000,1\n").encode()
        steps.append(resolve(dbfile, offer, bill)["status"])
        steps.append(resolve(dbfile, offer, bill)["status"])
        revoke(dbfile)
        steps.append(resolve(dbfile, offer)["status"])
        need(steps == ["pending", "hold", "check", "claimed", "consumed", "revoked"])
        return {"steps": steps, "sent": 0, "orders": 0}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    tasks = parser.add_subparsers(dest="cmd", required=True)
    tasks.add_parser("demo")
    for op in ("enroll", "revoke", "mcp", "inspect", "claim", "publish", "archive"):
        p = tasks.add_parser(op)
        p.add_argument("file", type=Path)
        if op == "enroll":
            p.add_argument("watch", type=Path)
            p.add_argument("--consent", action="store_true", required=True)
            p.add_argument("--include-current", action="store_true", required=True)
        if op in ("inspect", "claim", "mcp"):
            p.add_argument("offer", type=Path)
        if op == "claim":
            p.add_argument("bill", type=Path)
        if op == "publish":
            p.add_argument("--format", choices=("html", "json"), required=True)
            p.add_argument("--revision", type=int, required=True)
            p.add_argument("--observed-ms", type=int, required=True)
            p.add_argument("--until-ms", type=int, required=True)
            p.add_argument("--available", type=int, choices=(0, 1), required=True)
        if op == "archive":
            p.add_argument("--through", required=True)
            p.add_argument("--full", action="store_true")
    args = parser.parse_args()
    try:
        cmd = args.cmd
        if cmd == "demo":
            result = demo()
        elif cmd == "publish":
            key, prices = a.parse(load(args.file), seller=True)
            val = a.public(
                key,
                prices,
                args.revision,
                args.observed_ms,
                args.until_ms,
                args.available,
            )
            sys.stdout.buffer.write(a.encode(val, args.format))
            return 0
        elif cmd == "archive":
            key, prices = a.parse(load(args.file), seller=False)
            day = (date.fromisoformat(args.through) - date(1970, 1, 1)).days + 1
            sys.stdout.buffer.write(a.history(key, prices, day, compact=not args.full))
            return 0
        elif cmd == "enroll":
            result = enroll(
                args.file,
                load(args.watch, True),
                consent=args.consent,
                include=args.include_current,
            )
        elif cmd == "revoke":
            result = revoke(args.file)
        elif cmd == "mcp":
            session = Session(args.file.absolute(), args.offer.absolute())
            db.rpc.serve(session, sys.stdin.buffer, sys.stdout.buffer)
            return 0
        else:
            result = resolve(
                args.file, args.offer, load(args.bill, True) if cmd == "claim" else None
            )
        print(json.dumps(result, separators=(",", ":")))
        return 0
    except ERRORS:
        print('{"status":"hold"}', file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
