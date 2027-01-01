"""One private watch against a dated daily file plus a current quote. No delivery."""

import argparse
import json
import re
import sys
from datetime import date
from pathlib import Path

from tools import offerwatch_renew_arrival as a
from tools import offerwatch_renew_arrival_agent as arrival
from tools import offerwatch_renew_daybook as book
from tools import offerwatch_renew_roster as db
from tools.offerwatch_renew_reprice_duration import duration

need = a.need
load = arrival.load
now = db.w.now
PENDING = b"pending"
FILE = "week.json"
ERRORS = arrival.ERRORS
HTML = "<p>판매자 {} 상품 {} 배송지 {} 판 {} 확인 {} 마감 {} 재고 {} 배송포함 {}원</p>"
FIELDS = (
    "shop",
    "sku",
    "zone",
    "revision",
    "observed_ms",
    "until_ms",
    "available",
    "total_krw",
)
PATTERN = re.compile(
    HTML.format(f"({a.NAME})", f"({a.NAME})", r"([0-9]{5})", *([r"([0-9]{1,15})"] * 5))
)


def encode(row, fmt):
    need(type(row) is list and len(row) == 8)
    a.scope(row[:3])
    rev, t, end, stock, total = row[3:]
    need(
        a.num(rev)
        and a.num(t) < a.num(end)
        and type(stock) is int
        and stock in (0, 1)
        and book.amount(total)
    )
    if fmt == "html":
        return HTML.format(*row).encode()
    need(fmt == "json")
    return json.dumps(
        dict(zip(FIELDS, row, strict=True)), separators=(",", ":")
    ).encode()


def decode(raw):
    need(type(raw) is bytes and 0 < len(raw) <= 4096)
    if raw.startswith(b"<"):
        fmt = "html"
        match = PATTERN.fullmatch(raw.decode())
        need(match)
        fields = match.groups()
        row = [*fields[:3], *map(int, fields[3:])]
    else:
        fmt = "json"
        obj = json.loads(raw)
        need(type(obj) is dict and list(obj) == list(FIELDS))
        row = list(obj.values())
    need(encode(row, fmt) == raw)
    return row


def prior(raw, sku, today):
    """A missing date stays unknown, including yesterday. Never backdate a file."""
    (shop, zone), days = book.parse(raw)
    need(type(today) is date and 2000 <= today.year <= 2099)
    n = today.toordinal()
    need(n - 7 <= min(days) and max(days) < n)
    day = (today - date(1970, 1, 1)).days
    return a.history(
        [shop, sku, zone], book.values(days, sku, n)[:-1], day, compact=False
    )


def enroll(path, watch, *, consent, include):
    need(consent is True and include is True)
    key, cap, minimum = a.watch(watch)
    with db.device(path, create=True) as d:
        d.update(
            profile="roster-1",
            kind="daybook-1",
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
        need(d["kind"] == "daybook-1")
        d["active"] = False
    return {"status": "revoked"}


def decide(d, sale, record, t):
    need(d["kind"] == "daybook-1" and type(t) is int and t >= d["created"])
    if not (d["active"] is True and d["include"] is True):
        return "revoked", None
    if record == PENDING or sale == PENDING:
        return "pending", None
    row = decode(sale)
    ref = a.archive(record)
    day = t // a.DAY
    end = min(row[5], row[4] + 30001, (day + 1) * a.DAY)
    if row[4] // a.DAY != day or not row[4] <= t < end or duration(end, t) is None:
        return "expired", None
    if d["claimed"] >= day:
        return "consumed", None
    if d["scope"] != row[:3] or ref[0] != d["scope"]:
        return "scope", None
    if ref[1] != day:
        return "period", None
    need(ref[2] == "week")
    if not row[6]:
        return "unavailable", None
    result = book.decision(ref[-1], row[7], d["cap"], d["minimum"])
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
        row = decode(sale)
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
            info = {"name": "offerwatch-daybook", "version": "0.1.0"}
            if "serverInfo" in envelope:
                envelope["serverInfo"] = info
            if "_meta" in envelope:
                envelope["_meta"][db.rpc.PREFIX + "serverInfo"] = info
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    for op in ("enroll", "revoke", "inspect", "claim", "mcp", "prior", "publish"):
        p = sub.add_parser(op)
        p.add_argument("file", type=Path)
        if op == "prior":
            p.add_argument("--sku", required=True)
            p.add_argument("--today", required=True)
        if op == "publish":
            p.add_argument("--sku", required=True)
            p.add_argument("--format", choices=("html", "json"), required=True)
            for flag in ("revision", "observed-ms", "until-ms"):
                p.add_argument("--" + flag, type=int, required=True)
        if op == "enroll":
            p.add_argument("watch", type=Path)
            p.add_argument("--consent", action="store_true", required=True)
            p.add_argument("--include-current", action="store_true", required=True)
        if op in ("inspect", "claim", "mcp"):
            p.add_argument("offer", type=Path)
        if op == "claim":
            p.add_argument("bill", type=Path)
    args = parser.parse_args()
    cmd = args.cmd
    try:
        if cmd == "prior":
            today = date.fromisoformat(args.today)
            need(today.isoformat() == args.today)
            sys.stdout.buffer.write(prior(book.read(args.file), args.sku, today))
            return 0
        if cmd == "publish":
            (shop, zone), days = book.parse(book.read(args.file))
            d = max(days)
            price = days[d].get(args.sku)
            need(
                d - date(1970, 1, 1).toordinal() == args.observed_ms // a.DAY
                and price is not None
            )
            sale = [
                shop,
                args.sku,
                zone,
                args.revision,
                args.observed_ms,
                args.until_ms,
                1,
                price,
            ]
            sys.stdout.buffer.write(encode(sale, args.format))
            return 0
        if cmd == "enroll":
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
