"""Bulletin pilot. Read one seller clock and a bounded public set of active sales."""

import http.client
import json
import ssl
import time
from subprocess import TimeoutExpired
from typing import NamedTuple

from . import offerwatch_renew_watchlist as wire
from . import offerwatch_renew_watchlist_agent as dbops
from .offerwatch_renew_watchlist import integer, require

ROOT = "/wp-json/offerwatch/v1/"
CATALOG = ROOT + "catalog"
BULLETIN = ROOT + "bulletin"
MAX_BYTES = 256 * 1024


class Page(NamedTuple):
    at: int
    items: dict[int, wire.Item]
    next: int | None
    more: bool


def parse(raw, path):
    require(path in (CATALOG, BULLETIN))
    require(type(raw) is bytes and len(raw) <= MAX_BYTES)
    obj = json.loads(raw.decode("utf8"), object_pairs_hook=wire.unique)
    require(type(obj) is dict and set(obj) == {"v", "at", "items", "next", "more"})
    integer(obj["v"], 1, 1)
    at = integer(obj["at"], 1, wire.EPOCH)
    nxt, more, rows = obj["next"], obj["more"], obj["items"]
    if nxt is not None:
        integer(nxt, at + 1, wire.EPOCH - 1)
    require(type(more) is bool and type(rows) is list)
    require(len(rows) <= 1000)
    require(not more or (path == BULLETIN and len(rows) == 300))
    products = {}
    skus = set()
    last = 0
    # Reuse the exact Watchlist row checks, including integer prices and SKU syntax.
    for pos in range(0, len(rows), 100):
        segment = json.dumps(
            {"v": 1, "at": at, "items": rows[pos : pos + 100]}
        ).encode()
        _, valid = wire.decode(segment)
        for item in valid.values():
            require(item.id > last and item.sku.lower() not in skus)
            if item.start is None:
                require(path == CATALOG)
            else:
                require(item.start <= at < item.end and item.sale == item.live)
            products[item.id] = item
            skus.add(item.sku.lower())
            last = item.id
    return Page(at, products, nxt, more)


def transport(origin, path):
    require(path in (CATALOG, BULLETIN))
    conn = http.client.HTTPSConnection(
        wire.host(origin), timeout=5, context=ssl.create_default_context()
    )
    conn._create_connection = wire.connect
    return download(conn, path)


def download(conn, path):
    try:
        require(path in (CATALOG, BULLETIN))
        conn.request(
            "GET",
            path,
            headers={
                "Accept": "application/json",
                "Cache-Control": "no-cache",
                "Connection": "close",
            },
        )
        response = conn.getresponse()
        require(
            response.status == 200
            and response.headers.get_content_type() == "application/json"
        )
        require(response.getheader("Content-Encoding", "identity") == "identity")
        require(response.getheader("Age", "0") == "0")
        require(
            "no-store"
            in [
                tok.strip().lower()
                for tok in response.getheader("Cache-Control", "").split(",")
            ]
        )
        require(
            all(
                response.getheader(h) is None
                for h in ("Set-Cookie", "Cart-Token", "Nonce")
            )
        )
        return parse(response.read(MAX_BYTES + 1), path)
    finally:
        conn.close()


def read(fetch, path, clock=time.time):
    sent = clock()
    page = fetch(path)
    wire.fresh(sent, page.at, clock())
    return page


def snapshot(fetch, clock=time.time):
    brief = read(fetch, BULLETIN, clock)
    if not brief.more:
        return brief, 1
    # Never merge a partial snapshot with later stock/price state, even on a timeout.
    full = read(fetch, CATALOG, clock)
    require(not full.more and full.at >= brief.at)
    return full, 2


def enroll(db, requests, page, now):
    """Atomic multi-item consent. A seller never sees these individual choices."""
    require(type(requests) is list and 1 <= len(requests) <= 100)
    require(not page.more and page.at <= now < page.at + 4)
    added = []
    ids = set()
    for request in requests:
        require(
            type(request) is dict and set(request) == {"id", "sku", "budget", "hours"}
        )
        pid = integer(request["id"], 1, 2147483647)
        cap = integer(request["budget"])
        hours = integer(request["hours"], 1, 720)
        item = page.items.get(pid)
        require(
            item
            and item.sku == request["sku"]
            and item.stock
            and item.sale is None
            and item.live == item.regular
            and pid not in ids
            and cap < item.total,
            "check SKU, stock, regular price and budget",
        )
        ids.add(pid)
        added.append((pid, item.sku, item.total, cap, now, now + hours * 3600))
    with db:
        dbops.prune(db, now)
        current = {row[0] for row in db.execute("SELECT id FROM watch")}
        require(
            not current.intersection(ids) and len(current) + len(ids) <= 100,
            "duplicate or over limit",
        )
        db.executemany("INSERT INTO watch VALUES(?,?,?,?,?,?)", added)
    return {"status": "added", "count": len(added), "as_of": page.at}


def next_read(page, sent, now, interval):
    normal = sent + interval
    if page.next is None:
        return normal
    # If the transition happened during the response, re-read promptly.
    return min(normal, max(now, page.next + 0.35))


def run(
    db,
    fetch,
    emit,
    interval,
    notify=None,
    limit=None,
    clock=time.time,
    sleep=time.sleep,
):
    """One live local consumer. An entire response is invalidated on overflow failure."""
    calls = failures = 0
    while True:
        if not dbops.pending(db, clock()):
            emit({"status": "empty"})
            return
        sent = clock()
        calls += 1
        try:
            page, reads = snapshot(fetch, clock)
            now = clock()
            wire.fresh(sent, page.at, now)
        except (OSError, http.client.HTTPException, ValueError, RecursionError):
            failures += 1
            due = max(
                clock() + 1, sent + min(3600, interval * 2 ** min(failures - 1, 5))
            )
            emit({"status": "unavailable", "next": due})
        else:
            failures = 0
            due = next_read(page, sent, now, interval)
            found = dbops.decide(db, sent, (page.at, page.items), now)
            for item, until in found:
                status = "candidate"
                if clock() >= min(sent + 3, until - 0.53):
                    status = "late"
                elif notify is not None:
                    try:
                        status = "submitted" if notify(item, until) else "unconfirmed"
                    except (OSError, TimeoutExpired):
                        status = "unconfirmed"
                emit(
                    {
                        "status": status,
                        "id": item.id,
                        "sku": item.sku,
                        "total_krw": item.total,
                        "until": until,
                        "as_of": page.at,
                        "reads": reads,
                    }
                )
            if not found or dbops.pending(db, clock()):
                emit(
                    {"status": "waiting", "next": due, "as_of": page.at, "reads": reads}
                )
        if limit == calls or not dbops.pending(db, clock()):
            return
        while (delay := due - clock()) > 0:
            sleep(min(5, delay))
            if not dbops.pending(db, clock()):
                return
