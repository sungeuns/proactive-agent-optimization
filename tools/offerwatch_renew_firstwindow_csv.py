"""Import a single test SKU. Historical eligibility only, no current cart or network."""

import argparse
import csv
import io
import json
import re
import sys
from itertools import pairwise

from . import offerwatch_renew_firstwindow as app
from . import offerwatch_renew_firstwindow_signal as signal

FIELDS = ["seq", "at", "price", "shipping", "until"]
SIZE = 262144
need = app.need


def read(raw):
    need(type(raw) is bytes and 0 < len(raw) <= SIZE)
    records = csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
    need(next(records, None) == FIELDS)
    rows = []
    for row in records:
        need(len(row) == 5 and len(rows) < 1024)
        need(all(re.fullmatch(r"0|[1-9][0-9]{0,15}", part) for part in row))
        rows.append(list(map(int, row)))
    doc = {"sku": "INBOX-0", "currency": "KRW", "rows": rows}
    app.summarize(doc, 0)
    need(rows[0][0] == 1)
    return doc


def export(doc):
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(FIELDS)
    writer.writerows(doc["rows"])
    return buf.getvalue().encode()


def audit(doc, seen, limit):
    rows = doc["rows"]
    app.number(seen, len(rows))
    app.number(limit, 2 * 10**9)
    prev = rows[seen - 1]
    prices = [sum(r[2:4]) for r in rows]
    totals = prices[seen - 1 :]
    movements = [
        i for i in range(seen, len(prices)) if prices[i] <= limit < prices[i - 1]
    ]
    reply = app.summarize(doc, seen)
    exact = app.eligible(prev, reply, limit)
    need(exact == (totals[-1] <= limit < max(totals)))
    hint = signal.publish(doc)
    decision = signal.route(prev, hint, limit)
    need(decision == "uncertain" or (decision == "cart") == exact)
    return {
        "scope": "historical only, at the final revision, no display",
        "revisions": len(rows),
        "changesAfterSeen": len(totals) - 1,
        "dropSignals": sum(a > b for a, b in pairwise(totals)),
        "firstCrossingSeq": movements[0] + 1 if movements else None,
        "crossings": len(movements),
        "finalTotal": prices[-1],
        "currentOnly": totals[-1] <= limit < totals[0],
        "recent16": totals[-1]
        <= limit
        < max([totals[0]] + [v for i, v in hint["recent"] if i > seen]),
        "publicRoute": decision,
        "window": exact,
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("format", choices=["example", "store", "public", "audit"])
    p.add_argument("--seen", type=int)
    p.add_argument("--limit", type=int)
    args = p.parse_args()
    try:
        if args.format == "example":
            sys.stdout.buffer.write(export(app.sample()))
            return
        doc = read(sys.stdin.buffer.read(SIZE + 1))
        if args.format == "audit":
            result = audit(doc, args.seen, args.limit)
        elif args.format == "public":
            result = signal.publish(doc)
        else:
            result = doc
        print(json.dumps(result, separators=(",", ":")))
    except (TypeError, ValueError, KeyError, IndexError, OSError, csv.Error):
        print(json.dumps({"action": "hold"}))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
