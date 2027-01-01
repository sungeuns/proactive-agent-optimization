"""Synthetic prices, compact trial design and shared paths for observation replay."""

from hashlib import sha256
from pathlib import Path

from tools import offerwatch_renew_bulletin as api
from tools import offerwatch_renew_switchboard_server as previous
from tools.offerwatch_renew_watchlist import Item

BASE = Path(__file__).resolve().parents[1]
METHODS = ("full", "compact", "full.gz", "compact.gz")
SIZES = (1, 100, 1000)
COUNT = 4
SERIES = ("initial",) + ("single",) * 8 + ("tenth",) * 4 + ("all",) * 3
EXTRA = ("idle", "away", "return", "drop", "next", "repair", "confirm")


def fingerprints():
    files = [
        "research/catch-renew-compact-scale-plan.ko.md",
        "optional/catch_renew_compact_scale_live.py",
        "optional/catch_renew_compact_scale_run.sh",
        "optional/catch_renew_compact_scale_model.py",
        "tools/offerwatch_renew_bulletin.py",
        "tools/offerwatch_renew_switchboard_server.py",
        "tools/offerwatch_renew_switchboard.py",
        "tools/offerwatch_renew_watchlist.py",
        "tools/offerwatch_renew_compact_codec.py",
        "tools/offerwatch_renew_compact_server.py",
    ]
    return {path: sha256((BASE / path).read_bytes()).hexdigest() for path in files}


def readers(reverse):
    entries = [(key, k) for k in range(COUNT) for key in METHODS]
    return entries[::-1] if reverse else entries


def plan(size):
    return SERIES + (EXTRA if size == 100 else ())


def audience(key, stage, index):
    if stage == "away":
        return index > 0
    if stage == "return":
        return index == 0
    if stage == "repair":
        return key.startswith("compact") and index == 0
    return True


def advance(size, stage, prices, revision):
    if stage == "initial":
        return [90000 + (i * 137) % 7777 for i in range(size)]
    changed = {
        "tenth": (size + 9) // 10,
        "all": size,
        "idle": 0,
        "return": 0,
        "repair": 0,
    }.get(stage, 1)
    new = prices.copy()
    for offset in range(changed):
        i = (revision * 17 + offset) % size
        new[i] -= 1
    return new


def catalog(prices, since, at):
    items = {
        i: Item(i, f"SALE-{i:04}", 120000, p, 5000, True, p, since, since + 480)
        for i, p in enumerate(prices, 1)
    }
    return api.Page(at, items, None, False)


def header(gzip):
    value = b"Content-Encoding: gzip\r\n" if gzip else b""
    return (
        b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream; charset=utf-8\r\n"
        b"Cache-Control: no-store\r\nTransfer-Encoding: chunked\r\n"
        + value
        + b"Connection: close\r\n\r\n"
    )


def response(body):
    return (
        b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nCache-Control: no-store\r\n"
        + f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode()
        + body
    )


def payload(page):
    return previous.encode(page)[6:-2]
