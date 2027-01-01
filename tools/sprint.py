"""One short Korean guest watch. Read only the cart this process just created."""

import argparse
import http.client
import os
import re
import secrets
import select
import socket
import sys
import time
from pathlib import Path

from tools import bell
from tools.bell import c, counter, integer, memory, require

SPAN = 120000
CART = c.API + "cart"


def token(value):
    require(type(value) is str and re.fullmatch("[A-Za-z0-9._=-]{1,4096}", value))
    return value


def again(fetch, key):
    """No user-supplied URL, cookies, redirects or write requests on the repeat path."""
    nonce = secrets.token_hex(16)
    headers = {
        "X-OfferWatch-Check": nonce,
        "Accept": "application/json",
        "Cache-Control": "no-cache, no-store",
        "Cart-Token": token(key),
    }
    conn = http.client.HTTPSConnection(fetch.host, context=fetch.ssl, timeout=5)
    try:
        if fetch.lab:
            sock = socket.create_connection(("127.0.0.1", fetch.lab[0]), timeout=5)
            conn.sock = fetch.ssl.wrap_socket(sock, server_hostname=fetch.host)
        began = c.millis()
        conn.request("GET", CART, headers=headers)
        with conn.getresponse() as response:
            require(
                response.status == 200
                and response.headers.get_content_type() == headers["Accept"]
            )
            require(response.getheader("Age", "0") == "0")
            require(response.getheader("X-OfferWatch-Rates") == nonce)
            raw = response.read(c.LIMIT + 1)
            require(0 < len(raw) <= c.LIMIT)
            fetch.traffic.append([began, c.millis(), 200, len(raw)])
            return raw, token(response.getheader("Cart-Token"))
    finally:
        conn.close()


def location(address, blank=False):
    require(
        type(address) is dict
        and address["country"] in (("", "KR") if blank else ("KR",))
    )
    require(address["postcode"] == ("" if blank else counter.POSTAL))
    require(
        all(v == "" for k, v in address.items() if k not in ("country", "postcode"))
    )


def inspect_cart(raw, p):
    d = memory.parse(raw)
    values = c.decode_cart(d, p["item"], counter.POSTAL)
    for address in (
        d["shipping_address"],
        d["billing_address"],
        d["shipping_rates"][0]["destination"],
    ):
        location(address)
    row = d["items"][0]
    limits = row["quantity_limits"]
    require(
        integer(limits["maximum"])
        and integer(limits["minimum"])
        and limits["minimum"] == 1
    )
    require(integer(limits["multiple_of"]) and limits["multiple_of"] == 1)
    require(row["item_data"] == [] and row["show_backorder_badge"] is False)
    require(row["low_stock_remaining"] is None or integer(row["low_stock_remaining"]))
    require(
        row.get("is_in_stock", True) is True and row.get("is_purchasable", True) is True
    )
    require(values[1] == p["shipping"] and type(d["fees"]) is list)
    fees = 0
    for fee in d["fees"]:
        part = fee["totals"]
        require(
            part["currency_code"] == "KRW"
            and integer(part["currency_minor_unit"], 0)
            and part["currency_minor_unit"] == 0
        )
        require(c.money(part["total_tax"]) == 0)
        fees += c.money(part["total"])
    require(fees == values[2])
    return values


def quote(fetch, key, p, active):
    if key is not None:
        active()
        raw, fresh_key = again(fetch, key)
        return inspect_cart(raw, p), fresh_key

    last = None

    def collect(path, previous, payload):
        nonlocal last
        raw, k = fetch(path, previous, payload)
        d = memory.parse(raw)
        for address in ("billing_address", "shipping_address"):
            location(d[address], blank=path == CART)
        last = raw, token(k)
        return last

    got = c.fresh(collect, p | {"postal": counter.POSTAL}, active)
    raw, k = last
    require(got == inspect_cart(raw, p))
    return got, k


def start(policy, twice, stamp):
    require(type(policy) is dict and integer(policy["shipping"], 0))
    grant = bell.validate({k: v for k, v in policy.items() if k != "shipping"}, stamp)
    return {
        "direct": True,
        "grant": grant,
        "history": {str(policy["item"][0]): [None, 0, 0]},
        "limit": 2 if twice else 1,
        "started": stamp,
        "spent": 0,
        "last": 0,
        "seen": 0,
        "end": min(stamp + SPAN, policy["until"] * 1000),
    }


def tick(s, p, msg, key, fetch, active):
    stamp = c.millis()
    require(s["started"] <= stamp < s["end"])
    i, sku, cap = p["item"]
    side, used, _ = s["history"][str(i)]
    record = {"at": stamp, "spent": s["spent"], "alerts": [], "traffic": []}
    deadline = min(stamp + memory.DURATION, s["end"])
    if used >= s["limit"] or s["spent"] >= p["budget"]:
        return record | {"state": "done"}, None
    if side is not None:
        ready = bell.unpack(msg, p["origin"], [i, sku], stamp, incoming=True)
        require("total" in msg)
        if ready <= s["seen"] or ready < s["started"] or msg["expires"] <= stamp:
            return record | {"state": "old"}, key
        if bell.same_side(side, msg, cap):
            s["seen"] = ready
            return record | {"state": "skip"}, key
        if stamp < s["last"] + p["interval"] * 1000:
            return record | {"state": "wait"}, key
        deadline = min(deadline, msg["expires"])
        s["seen"] = ready
    else:
        require(msg is None and key is None)
    s["spent"] += 1
    s["last"] = stamp

    def authorized():
        active()
        require(stamp <= c.millis() < deadline)

    values, next_key = quote(fetch, key, p, authorized)
    authorized()
    checked = c.millis()
    require(msg is None or msg["total"] == values[-1])
    batch = memory.plan(s, b"", stamp, True)
    batch["expires"] = deadline
    receipt = c.compact(
        {
            "origin": p["origin"],
            "token": batch["token"],
            "context": memory.CONTEXT,
            "quotes": [[i, sku, checked, *values]],
        }
    )
    reply = memory.confirm(s, batch, receipt, c.millis())
    del s["batch"]
    return record | reply | {
        "state": "checked",
        "spent": s["spent"],
        "traffic": fetch.traffic,
        "values": values,
    }, next_key


def mono():
    return time.monotonic_ns() // 1000000


def events(fd, remaining):
    buf = b""
    while (ms := remaining()) > 0:
        if b"\n" in buf:
            raw, buf = buf.split(b"\n", 1)
            require(0 < len(raw) < bell.MAX_LINE)
            yield memory.parse(raw)
        else:
            require(len(buf) < bell.MAX_LINE)
            if not select.select([fd], [], [], min(ms, 500) / 1000)[0]:
                continue
            block = os.read(fd, bell.MAX_LINE)
            if not block:
                require(not buf)
                return
            buf += block


def watch(a):
    folder = a.folder.absolute()
    require(folder.resolve(strict=True) == folder)
    lab = (int(a.lab[0]), a.lab[1]) if a.lab else None
    with memory.exclusive(folder) as fd:
        p = memory.current(folder)
        started = mono()
        s = start(p, a.twice, c.millis())
        if lab:
            require(p["origin"] == c.LAB and 1024 <= lab[0] <= 65535)
        os.close(
            os.open("used", os.O_WRONLY | os.O_EXCL | os.O_CREAT, 0o600, dir_fd=fd)
        )
        os.fsync(fd)

    def remaining():
        require(memory.current(folder) == p)
        return min(s["end"] - c.millis(), started + SPAN - mono())

    def active():
        require(remaining() > 0)

    key = None
    incoming = events(sys.stdin.fileno(), remaining)
    msg = None
    while True:
        fetch = c.HTTPS(p["origin"], lab)
        row, key = tick(s, p, msg, key, fetch, active)
        if not a.reuse:
            key = None
        active()
        finished = c.millis()
        require(
            finished < s["end"] and all(finished < r["expires"] for r in row["alerts"])
        )
        out = (
            row | {"finished": finished}
            if lab
            else {k: row[k] for k in ("state", "alerts")}
        )
        print(c.compact(out).decode(), flush=True)
        if (
            s["spent"] >= p["budget"]
            or s["history"][str(p["item"][0])][1] >= s["limit"]
        ):
            return
        msg = next(incoming, None)
        if msg is None:
            return


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    sub = cli.add_subparsers(dest="action", required=True)
    sub.add_parser("demo")
    run = sub.add_parser("watch", allow_abbrev=False)
    run.add_argument("folder", type=Path)
    run.add_argument("--guest-cart", action="store_true", required=True)
    mode = run.add_mutually_exclusive_group(required=True)
    mode.add_argument("--reuse", action="store_true")
    mode.add_argument("--fresh", action="store_true")
    run.add_argument("--twice", action="store_true")
    run.add_argument("--lab", nargs=2, metavar=("PORT", "CA"))
    a = cli.parse_args()
    if a.action == "demo":
        n = bell.demo()["total"]["carts"]
        print(
            c.compact(
                {
                    "example_only": True,
                    "checks": n,
                    "fresh_requests": 3 * n,
                    "reuse_requests": 2 + n,
                }
            ).decode()
        )
        return
    try:
        watch(a)
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        IndexError,
        OverflowError,
        RecursionError,
        http.client.HTTPException,
        KeyboardInterrupt,
    ):
        cli.exit(2, "Watch stopped. Check permission, store, time and cart.\n")


if __name__ == "__main__":
    main()
