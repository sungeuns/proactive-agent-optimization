"""Public hints help choose when to fetch. They never authorize an alert."""

import json
import re

from .offerwatch_renew_watchlist import MAX, SKU, integer, require


def rows(page):
    require(not page.more)
    return [
        [v.id, v.sku, v.total]
        for v in page.items.values()
        if v.stock and v.sale is not None
    ]


def event(kind, seq, offers):
    """One SSE event per save, including empty results, from an approved snapshot."""
    integer(seq, 1)
    require(type(offers) is list and len(offers) <= 300)
    last = 0
    for row in offers:
        require(type(row) is list and len(row) == 3)
        pid, sku, total = row
        last = integer(pid, last + 1, 2147483647)
        require(type(sku) is str and SKU.fullmatch(sku))
        integer(total, 1, MAX)
    if kind == "any":
        data = "1" if offers else "0"
    elif kind == "id":
        data = json.dumps([item[0] for item in offers], separators=(",", ":"))
    elif kind == "json":
        data = json.dumps(offers, separators=(",", ":"))
    elif kind == "html":
        body = "".join(
            f"<tr><td>{i}</td><td>{s}</td><td>{t}</td></tr>" for i, s, t in offers
        )
        data = "<table>" + body + "</table>"
    else:
        raise ValueError("unsupported signal")
    return f"id: {seq}\ndata: {data}\n\n".encode("ascii")


ROW = re.compile(
    r"<tr><td>([0-9]{1,10})</td><td>([A-Za-z0-9._-]{1,80})</td><td>([0-9]{1,16})</td></tr>"
)


def match(kind, frame, seq, watches):
    """Recognize only the pilot's canonical event. A gap requires a new snapshot."""
    require(type(frame) is bytes and 0 < len(frame) <= 65536)
    head, data, empty, end = frame.decode("ascii").split("\n")
    require(
        head == f"id: {integer(seq, 1)}"
        and data.startswith("data: ")
        and not empty
        and not end
    )
    text = data[6:]
    if kind == "any":
        require(text in ("0", "1"))
        return text == "1"
    if kind == "html":
        records = [[int(i), sku, int(n)] for i, sku, n in ROW.findall(text)]
    elif kind in ("id", "json"):
        records = json.loads(text)
    else:
        raise ValueError("unsupported signal")
    require(type(records) is list and len(records) <= 300)
    last = 0
    hit = False
    for row in records:
        if kind == "id":
            last = integer(row, last + 1, 2147483647)
            hit |= last in watches
            continue
        require(type(row) is list and len(row) == 3)
        pid, sku, total = row
        last = integer(pid, last + 1, 2147483647)
        require(type(sku) is str and SKU.fullmatch(sku))
        integer(total, 1, MAX)
        local = watches.get(pid)
        hit |= bool(local and sku == local[0] and total <= local[1])
    if kind == "id":
        require(json.dumps(records, separators=(",", ":")) == text)
    else:
        require(event(kind, seq, records) == frame)
    return hit
