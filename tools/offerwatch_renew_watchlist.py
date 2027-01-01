"""Strict public Watchlist v1 input. Only operator-specified HTTPS stores."""

import http.client
import ipaddress
import json
import re
import socket
import ssl
import time
from typing import NamedTuple

ENDPOINT = "/wp-json/offerwatch/v1/watchlist"
MAX = 10**12 - 1
EPOCH = 4102444800
LIMIT = 131072
SKU = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,49}")


def require(condition, message="invalid public list"):
    if not condition:
        raise ValueError(message)


def integer(n, low=1, high=MAX):
    require(type(n) is int and low <= n <= high)
    return n


def host(origin):
    require(type(origin) is str and origin.startswith("https://"))
    name = origin[8:]
    labels = name.split(".")
    require(2 <= len(labels) and len(name) <= 253)
    require(re.fullmatch("[a-z]{2,63}", labels[-1]))
    for label in labels:
        require(re.fullmatch("[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label))
    return name


class Item(NamedTuple):
    id: int
    sku: str
    regular: int
    live: int
    fee: int
    stock: bool
    sale: int | None
    start: int | None
    end: int | None

    @property
    def total(self):
        return self.live + self.fee


def unique(pairs):
    data = dict(pairs)
    require(len(data) == len(pairs))
    return data


def decode(raw):
    require(type(raw) is bytes and len(raw) <= LIMIT)
    value = json.loads(raw.decode("utf8"), object_pairs_hook=unique)
    require(type(value) is dict and set(value) == {"v", "at", "items"})
    integer(value["v"], 1, 1)
    at = integer(value["at"], 1, EPOCH)
    rows = value["items"]
    require(type(rows) is list and len(rows) <= 100)
    products = {}
    skus = set()
    prev = 0
    for row in rows:
        require(type(row) is list and len(row) == 9)
        item = Item(*row)
        prev = integer(item.id, prev + 1, 2147483647)
        require(type(item.sku) is str and SKU.fullmatch(item.sku))
        require(item.sku.lower() not in skus)
        skus.add(item.sku.lower())
        integer(item.fee, 0)
        integer(item.regular, 1, MAX - item.fee)
        integer(item.live, 1, item.regular)
        require(type(item.stock) is bool)
        if item.sale is None:
            require(item.start is item.end is None)
        else:
            integer(item.sale, 1, item.regular - 1)
            integer(item.start, 1, EPOCH - 1)
            integer(item.end, max(item.start, at) + 1, EPOCH)
            require(item.live in (item.sale, item.regular))
        products[item.id] = item
    return at, products


def connect(address, timeout, source_address):
    # Keep the verified TLS name. Connect directly to the checked numeric address.
    name, port = address
    for family, kind, proto, _, endpoint in socket.getaddrinfo(
        name, port, type=socket.SOCK_STREAM
    ):
        ip = ipaddress.ip_address(endpoint[0])
        if ip.is_global and not ip.is_multicast:
            with_socket = socket.socket(family, kind, proto)
            try:
                with_socket.settimeout(timeout)
                with_socket.connect(endpoint)
                return with_socket
            except BaseException:
                with_socket.close()
                raise
    raise OSError("public address required")


def download(conn, extra=None):
    try:
        conn.request(
            "GET",
            ENDPOINT,
            headers={
                "Accept": "application/json",
                "Cache-Control": "no-cache",
                "Connection": "close",
                **(extra or {}),
            },
        )
        r = conn.getresponse()
        require(r.status == 200 and r.headers.get_content_type() == "application/json")
        require(r.getheader("Content-Encoding", "identity") == "identity")
        require(r.getheader("Age", "0") == "0")
        require(
            "no-store"
            in [s.strip().lower() for s in r.getheader("Cache-Control", "").split(",")]
        )
        require(
            all(r.getheader(h) is None for h in ("Set-Cookie", "Cart-Token", "Nonce"))
        )
        return decode(r.read(LIMIT + 1))
    finally:
        conn.close()


def read(origin):
    conn = http.client.HTTPSConnection(
        host(origin), timeout=5, context=ssl.create_default_context()
    )
    conn._create_connection = connect
    return download(conn)


def fresh(sent, at, now):
    # at has only whole-second resolution. A forward-dated response never fires early.
    require(
        0 <= now - sent <= 3 and int(sent) <= at <= int(now),
        "stale list or unsynchronised clocks",
    )


def desktop(item, until, env=None):
    import subprocess

    duration = min(6000, int(1000 * (until - time.time())) - 180)
    if duration < 350:
        return False
    ret = subprocess.run(
        [
            "/usr/bin/gdbus",
            "call",
            "--session",
            "--dest",
            "org.freedesktop.Notifications",
            "--object-path",
            "/org/freedesktop/Notifications",
            "--method",
            "org.freedesktop.Notifications.Notify",
            "OfferWatch",
            "0",
            "",
            "OfferWatch   /   " + item.sku,
            f"공개가 + 배송비  ·  {item.total:,}원",
            "[]",
            '{"transient": <true>}',
            str(duration),
        ],
        check=False,
        capture_output=True,
        stdin=subprocess.DEVNULL,
        timeout=2,
        env=env,
    )
    return ret.returncode == 0 and bool(
        re.fullmatch(rb"\(uint32 [1-9][0-9]*,\)", ret.stdout.strip())
    )
