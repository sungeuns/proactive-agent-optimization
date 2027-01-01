"""Opt-in local MCP watch for a new price drop after a sustained high price."""

import argparse
import json
import re
import sys
from datetime import date
from pathlib import Path

from tools import offerwatch_renew_daybook_agent as daybook
from tools import offerwatch_renew_intraday as spans
from tools import offerwatch_renew_roster as db
from tools.offerwatch_renew_reprice_duration import duration

a = daybook.a
need = spans.need
now = daybook.now
load = daybook.load
ERRORS = daybook.ERRORS
PENDING = daybook.PENDING
FILE = daybook.FILE
paths = daybook.paths
FORM = "<p>당일 유지 기준 {}ms</p>"
PAST = "<p>구간 {}~{}ms 배송포함 {}원 재고 {}</p>"
ITEM = re.compile(PAST.format(*([r"([0-9]{1,9})"] * 4)))
START = re.compile(FORM.format(r"([0-9]{1,8})"))


def encode(row, rows, minimum, fmt):
    current = daybook.encode(row, fmt)
    spans.bounded(minimum)
    need(type(rows) is list and rows == spans.normalize(rows))
    need(not rows or (minimum and rows[-1][1] <= row[4] % a.DAY))
    if fmt == "html":
        raw = (
            current
            + (FORM.format(minimum) + "".join(PAST.format(*x) for x in rows)).encode()
        )
    else:
        raw = json.dumps(
            {"current": json.loads(current), "minimum_ms": minimum, "intervals": rows},
            separators=(",", ":"),
        ).encode()
    need(len(raw) <= 4096)
    return raw


def decode(raw):
    need(type(raw) is bytes and 0 < len(raw) <= 4096)
    if raw.startswith(b"<"):
        fmt = "html"
        body = raw.decode()
        first = daybook.PATTERN.match(body)
        need(first)
        row = daybook.decode(first.group().encode())
        m = START.match(body, first.end())
        need(m)
        minimum = int(m[1])
        rows = [list(map(int, x)) for x in ITEM.findall(body, m.end())]
    else:
        fmt = "json"
        data = json.loads(raw)
        need(type(data) is dict)
        row = daybook.decode(
            json.dumps(data.get("current"), separators=(",", ":")).encode()
        )
        minimum, rows = data.get("minimum_ms"), data.get("intervals")
    need(encode(row, rows, minimum, fmt) == raw)
    return row, rows, minimum


def publish(row, rows, minimum, fmt, compact=True):
    # Check all original timestamps even when a bad row would be discarded.
    daybook.encode(row, fmt)
    intervals = spans.normalize(rows)
    need(not intervals or intervals[-1][1] <= row[4] % a.DAY)
    if compact:
        intervals = spans.select(intervals, minimum)
    return encode(row, intervals, minimum, fmt)


def enroll(path, watch, *, consent, minimum):
    """Zero is reserved for the explicitly requested current-price control."""
    need(consent is True)
    spans.bounded(minimum)
    key, cap, drop = a.watch(watch)
    with db.device(path, create=True) as d:
        d.update(
            profile="roster-1",
            kind="intraday-1",
            scope=key,
            cap=cap,
            minimum=drop,
            sustained=minimum,
            active=True,
            include=True,
            created=now(),
            claimed=-1,
        )
    return {"status": "watching"}


def revoke(path):
    with db.device(path) as d:
        need(d["kind"] == "intraday-1")
        d["active"] = False
    return {"status": "revoked"}


def decide(d, sale, record, t):
    need(d["kind"] == "intraday-1")
    if d["active"] is not True:
        return "revoked", None
    if sale == PENDING or record == PENDING:
        return "pending", None
    row, intervals, minimum = decode(sale)
    need(d["sustained"] == minimum)
    status, item = daybook.decide(
        d | {"kind": "daybook-1"}, daybook.encode(row, "json"), record, t
    )
    if item is None:
        return status, item
    if minimum:
        start = max(0, d["created"] - (row[4] // a.DAY) * a.DAY)
        if not spans.matches(intervals, start, minimum, d["cap"]):
            return "unproven", None
    return status, item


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
        row, _, _ = decode(sale)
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
            info = {"name": "offerwatch-intraday", "version": "0.1.0"}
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
            p.add_argument("--intervals", type=Path, required=True)
            p.add_argument("--minimum-ms", type=int, required=True)
            p.add_argument("--full", action="store_true")
            for flag in ("revision", "observed-ms", "until-ms"):
                p.add_argument("--" + flag, type=int, required=True)
        if op == "enroll":
            p.add_argument("watch", type=Path)
            p.add_argument("--consent", action="store_true", required=True)
            p.add_argument("--minimum-ms", type=int, required=True)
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
            sys.stdout.buffer.write(
                daybook.prior(daybook.book.read(args.file), args.sku, today)
            )
            return 0
        if cmd == "publish":
            (shop, zone), days = daybook.book.parse(daybook.book.read(args.file))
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
            intervals = spans.parse(spans.read(args.intervals))
            sys.stdout.buffer.write(
                publish(sale, intervals, args.minimum_ms, args.format, not args.full)
            )
            return 0
        if cmd == "enroll":
            spans.bounded(args.minimum_ms, 1)
            result = enroll(
                args.file,
                load(args.watch, True),
                consent=args.consent,
                minimum=args.minimum_ms,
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
