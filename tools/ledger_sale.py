"""Watch the first new sale, or the first new sale within a public price limit."""

import argparse
import http.client
import sys
from pathlib import Path

from tools import next_sale as n
from tools.bell import c, integer, memory, require

MODES = ("episode", "price")
FIELD = "offerwatch-ledger"
# An opening recorded as whole Unix seconds can be up to 999 ms later.
PAST = n.SKEW + 999


def validate(book, offer):
    require(type(book) is dict and set(book) == {"v", "instance", "since", "closed"})
    require(integer(book["v"]) and book["v"] == 1)
    require(book["instance"] == offer["instance"])
    since = book["since"]
    require(integer(since) and since <= offer["regular_at"])
    rows = book["closed"]
    require(type(rows) is list and len(rows) <= 64)
    at, low = since - 1, 0
    for row in rows:
        require(type(row) is list and len(row) == 2 and all(map(integer, row)))
        require(at < row[0] <= offer["regular_at"] and low < row[1])
        at, low = row
    return book


def prior(book, created, ceiling):
    """Only an unambiguous new episode may proceed to the private check."""
    if book["since"] * 1000 + PAST >= created:
        return "gap"
    for opened, low in reversed(book["closed"]):
        if opened * 1000 + PAST < created:
            break
        if ceiling is None or low <= ceiling:
            return "missed" if opened * 1000 > created + n.SKEW else "edge"
    return None


def begin(folder, policy, first):
    require(first in MODES)
    n.policy(policy, c.millis())
    folder.mkdir(mode=0o700)
    with memory.exclusive(folder) as fd:
        result = n.begin(folder / "device", policy)
        memory.save(
            folder, fd, {"first": first, "created": result["created"], "last": None}
        )
    return result | {"first": first}


def stop(folder):
    # Allow revocation between checkout requests, even while hear holds the parent lock.
    response = n.stop(folder / "device")
    with memory.exclusive(folder) as fd:
        memory.save(folder, fd, {"stopped": True})
    return response


class Bound:
    """Compare the same closed history on the public product and in the fresh cart."""

    def __init__(self, fetch, packet):
        self.fetch = fetch
        self.traffic = fetch.traffic
        self.packet = packet

    def __call__(self, path, previous, payload):
        raw, key = self.fetch(path, previous, payload)
        if path.endswith("/add-item"):
            fields = memory.parse(raw)["items"][0]["extensions"]
            book = validate(fields[FIELD], self.packet["offer"])
            require(book == self.packet["history"])
        return raw, key


def hear(folder, packet, factory=c.HTTPS):
    device = folder / "device"
    if "cancel" in packet:
        return n.cancel(device, packet)
    require(set(packet) == {"origin", "offer", "history"})
    notice = {k: packet[k] for k in ("origin", "offer")}
    with memory.exclusive(folder) as fd:
        host = memory.current(folder)
        state = n.current(device)
        first = host["first"]
        require(first in MODES and state["created"] == host["created"])
        policy = state["policy"]
        now = c.millis()
        n.policy(policy, now)
        require(state["created"] <= state["clock"] <= now)
        offer = n.unpack(notice, policy, now)
        book = validate(packet["history"], offer)
        last = host["last"]

        def silent(reason):
            return {
                "state": reason,
                "alerts": [],
                "hide": [1] if state["sent"] else [],
                "traffic": [],
                "spent": state["spent"],
            }

        if not n.recent(offer, now) or last and last["offer"]["read"] > offer["read"]:
            return silent("old") | {"hide": []}
        if last and last["offer"]["read"] == offer["read"] and last != packet:
            return silent("conflict")
        host["last"] = packet
        memory.save(folder, fd, host)
        ceiling = policy["item"][2] - policy["shipping"] if first == "price" else None
        reason = prior(book, state["created"], ceiling)
        if reason:
            return silent(reason)
        return n.hear(device, notice, lambda origin: Bound(factory(origin), packet))


def sample(origin, product, sku, factory=c.HTTPS):
    public = factory(origin)
    fields = None

    def capture(path):
        nonlocal fields
        raw, key = public(path)
        fields = memory.parse(raw)["extensions"]
        return raw, key

    result = n.sample(origin, product, sku, lambda _: capture)
    if result:
        result["history"] = validate(fields[FIELD], result["offer"])
    return result


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    sub = cli.add_subparsers(dest="action", required=True)
    for name in ("begin", "hear", "stop"):
        cmd = sub.add_parser(name, allow_abbrev=False)
        cmd.add_argument("folder", type=Path)
        if name == "begin":
            cmd.add_argument("--guest-cart", action="store_true", required=True)
            cmd.add_argument("--first", choices=MODES, required=True)
        if name == "hear":
            cmd.add_argument("--lab", nargs=2, metavar=("PORT", "CA"))
    pull = sub.add_parser("sample", allow_abbrev=False)
    pull.add_argument("origin")
    pull.add_argument("product", type=int)
    pull.add_argument("sku")
    sub.add_parser("demo")
    args = cli.parse_args()
    try:
        if args.action == "demo":
            from tools.ledger_demo import demo

            reply = demo()
        elif args.action == "sample":
            reply = sample(args.origin, args.product, args.sku)
            if reply is None:
                return
        elif args.action == "stop":
            reply = stop(args.folder.absolute())
        else:
            raw = sys.stdin.buffer.read(16385)
            require(len(raw) <= 16384)
            packet = memory.parse(raw)
            folder = args.folder.absolute()
            if args.action == "begin":
                reply = begin(folder, packet, args.first)
            else:
                lab = (int(args.lab[0]), args.lab[1]) if args.lab else None
                if lab:
                    require(n.current(folder / "device")["policy"]["origin"] == c.LAB)
                reply = hear(folder, packet, lambda origin: c.HTTPS(origin, lab))
                if not lab:
                    reply = {key: reply[key] for key in ("state", "alerts", "hide")}
        print(c.compact(reply).decode())
    except (
        ValueError,
        KeyError,
        IndexError,
        OSError,
        TypeError,
        AttributeError,
        OverflowError,
        RecursionError,
        http.client.HTTPException,
    ):
        cli.exit(2, "No verified decision. Check permission, coverage and clocks.\n")
