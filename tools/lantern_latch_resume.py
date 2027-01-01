"""Check a still-visible quote against a trusted public regional price history."""

import argparse
import re
import sys
from bisect import bisect_right
from itertools import pairwise

if __package__:
    from . import lantern_flash as f
else:
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import lantern_flash as f

need = f.need
WINDOW = 33
MAX_ROWS = 3000
TITLE = "OfferWatch · KRW"
HEADER = ["From", "To", "Revision and delivered total (KRW)"]


def validate(doc, *, raw=False):
    """An exact postcode cover with increasing revisions and decreasing totals."""
    key = "totals" if raw else "peaks"
    f.fields(doc, f.HEAD + (" totals" if raw else " first peaks"))
    f.identity(doc)
    rows = doc[key]
    seq = doc["seq"]
    if not raw:
        f.positive(doc["first"])
        need(seq - WINDOW < doc["first"] <= seq)
    need(type(rows) is list and 0 < len(rows) <= MAX_ROWS)
    next_code = 0
    edges = []
    for row in rows:
        need(type(row) is list and len(row) == 3)
        lo, hi, field = row
        need(next_code == f.number(lo) <= f.number(hi))
        edges.append(next_code)
        next_code = int(hi) + 1
        if raw:
            f.positive(field)
        else:
            need(type(field) is list and 0 < len(field) <= WINDOW)
            last_seq, last_price = doc["first"] - 1, 10**12
            for pair in field:
                need(type(pair) is list and len(pair) == 2)
                n, price = pair
                f.positive(n)
                f.positive(price)
                need(last_seq < n <= seq and price < last_price)
                last_seq, last_price = pair
            need(last_seq == seq)
    need(next_code == 100000 and len(f.encode(doc)) <= f.MAX)
    return edges


def advance(previous, board):
    """Update a shop's shared response once per complete, ordered price map."""
    edges = validate(board, raw=True)
    seq = first = board["seq"]
    prior = []
    if previous is not None:
        prior = validate(previous)
        need(f.identity(previous) == f.identity(board))
        need(seq == previous["seq"] + 1)
        first = max(previous["first"], seq - WINDOW + 1)
    cuts = sorted({*prior, *edges, 100000})
    rows = []
    for lo, stop in pairwise(cuts):
        value = board["totals"][bisect_right(edges, lo) - 1][2]
        old = previous["peaks"][bisect_right(prior, lo) - 1][2] if prior else []
        # A later price >= an earlier one answers every query that the earlier
        # observation could affect. Keep only undominated points in the window.
        stack = [[n, p] for n, p in old if n >= first and p > value]
        stack.append([seq, value])
        hi = f"{stop - 1:05d}"
        if rows and rows[-1][2] == stack:
            rows[-1][1] = hi
        else:
            rows.append([f"{lo:05d}", hi, stack])
            need(len(rows) <= MAX_ROWS)
    doc = {k: board[k] for k in f.HEAD.split()} | {"first": first, "peaks": rows}
    validate(doc)
    return doc


def quote(doc, code, origin):
    starts = validate(doc)
    f.positive(origin)
    need(doc["first"] <= origin <= doc["seq"])
    peaks = doc["peaks"][bisect_right(starts, f.number(code)) - 1][2]
    return next(price for n, price in peaks if n >= origin), peaks[-1][1]


def decide(doc, active, code, amount, cap, expected):
    """Withdraw-only input. Caller enforces consent and original wall-clock limit."""
    f.fields(active, f.HEAD)
    need(f.identity(doc) == f.identity(active))
    f.positive(expected)
    f.positive(amount)
    f.positive(cap)
    need(expected >= active["seq"] and amount <= cap)
    validate(doc)
    if doc["seq"] < active["seq"]:
        return "ignore"
    if doc["seq"] != expected or doc["first"] > active["seq"]:
        return "close"
    high, total = quote(doc, code, active["seq"])
    return "keep" if high <= cap and total == amount else "close"


def page(doc):
    """Canonical HTML table. Only restricted ASCII identity fields and integers."""
    validate(doc)
    meta = " ".join(str(doc[k]) for k in ("series", "item", "sku", "first", "seq"))
    title = f"<table><caption>{TITLE} · {meta}</caption><tr>"
    out = [title + "".join(f"<th>{s}</th>" for s in HEADER) + "</tr>"]
    for lo, hi, peaks in doc["peaks"]:
        values = " ".join(f"{n}={v}" for n, v in peaks)
        out.append(f"<tr><td>{lo}</td><td>{hi}</td><td>{values}</td></tr>")
    raw = ("".join(out) + "</table>").encode()
    need(len(raw) <= f.MAX)
    return raw


def read(raw):
    need(type(raw) is bytes and 0 < len(raw) <= f.MAX)
    if raw.startswith(b"{"):
        doc = f.parse(raw)
        validate(doc)
        need(raw == f.encode(doc))
        return doc
    text = raw.decode()
    prefix = f"<table><caption>{TITLE} · "
    need(text.startswith(prefix))
    heading, body = text[len(prefix) :].split("</caption>", 1)
    series, item, sku, first, seq = heading.split(" ")
    rows = []
    for lo, hi, data in re.findall(
        r"<tr><td>([0-9]{5})</td><td>([0-9]{5})</td><td>([0-9= ]+)</td></tr>",
        body,
    ):
        rows.append([lo, hi, [list(map(int, s.split("="))) for s in data.split()]])
    doc = {
        "series": series,
        "item": int(item),
        "sku": sku,
        "first": int(first),
        "seq": int(seq),
        "peaks": rows,
    }
    need(page(doc) == raw)
    return doc


def main():
    parser = argparse.ArgumentParser(
        description="Offline fixed ShopTrial example only."
    )
    parser.add_argument("cap", type=int)
    args = parser.parse_args()
    try:
        snapshot = read(sys.stdin.buffer.read(f.MAX + 1))
        active = {"series": "ShopTrial", "item": 10, "sku": "LOC01", "seq": 24}
        outcome = decide(snapshot, active, "63122", 99000, args.cap, 26)
        need(outcome != "ignore")
        print(outcome)
    except (ValueError, TypeError, KeyError, IndexError, OverflowError, RecursionError):
        parser.error("Invalid example. Close the old display.")


if __name__ == "__main__":
    main()
