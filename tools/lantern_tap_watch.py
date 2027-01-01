"""Consume approved local Tap notices. The host supplies a fresh guest receipt."""

import argparse
import json
import sqlite3
import sys
import time
from contextlib import closing
from pathlib import Path

if __package__:
    from . import lantern_tap as tap
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import lantern_tap as tap

peak = tap.peak
check = tap.check


def join(path, identity, budget):
    peak.start(path, identity, budget, "peaks")


def parse(raw, identity, clock):
    check(type(raw) is bytes and 0 < len(raw) < 1024)
    event = peak.decode(raw)
    peak.fields(event, tap.KEYS)
    check(
        tap.valid(event) and [event[k] for k in ("series", "id", "sku")] == identity[1:]
    )
    check(
        peak.number(event["seq"])
        and peak.number(event["expires"])
        and clock < event["expires"] <= clock + 15
    )
    if event["seq"] == 1:
        check(event["rev"] == 1 and event["prev"] is None)
    else:
        check(peak.number(event["prev"]) and tap.total(event) < event["prev"])
    return event


def receive(path, shop, raw, clock=None):
    with closing(peak.core.connect(path, shop)) as db, db:
        identity, _, old, body, budget, _, pending = peak.state(db, shop)
        event = parse(raw, identity, int(time.time()) if clock is None else clock)
        seq = event["seq"]
        if seq == old:
            check(tap.encode(event) == body)
            return {
                "seq": seq,
                "decision": "retry" if pending else "duplicate",
                "check": bool(pending),
            }
        check(seq == old + 1)
        if old:
            previous = peak.decode(body)
            check(event["rev"] > previous["rev"])
            last = tap.total(previous)
            check(
                event["prev"] >= last
                and (event["rev"] > previous["rev"] + 1 or event["prev"] == last)
            )
        fits = tap.total(event) <= budget
        hit = bool(old and fits and event["prev"] > budget)
        if pending and fits and not hit:
            hit = True
            decision = "retry"
        else:
            decision = (
                "start"
                if not old
                else "entered"
                if hit
                else "inside"
                if fits
                else "outside"
            )
        db.execute("UPDATE source SET seq=?,raw=?", (seq, tap.encode(event)))
        db.execute("UPDATE watch SET inside=?,pending=?", (int(fits), int(hit)))
        return {"seq": seq, "decision": decision, "check": hit}


def confirm(path, shop, proof, clock=None):
    peak.fields(proof, "shop seq cart")
    check(proof["shop"] == shop and peak.number(proof["seq"]))
    with closing(peak.core.connect(path, shop)) as db, db:
        identity, _, seq, raw, budget, inside, pending = peak.state(db, shop)
        check(inside and pending and seq == proof["seq"])
        event = parse(raw, identity, int(time.time()) if clock is None else clock)
        cart = proof["cart"]
        got = peak.core.cart.receipt(cart)
        check(
            cart["id"] == event["id"]
            and got["sku"] == event["sku"]
            and got["unit"] == event["unit"]
            and got["shipping"] == event["fee"]
            and got["total"] <= budget
        )
        check(db.execute("UPDATE watch SET pending=0 WHERE pending=1").rowcount == 1)
        return {"sku": got["sku"], "matched_krw": got["total"]}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("db", type=Path)
    p.add_argument("shop")
    a = p.add_subparsers(dest="op", required=True)
    j = a.add_parser("join")
    j.add_argument("series")
    j.add_argument("product", type=int)
    j.add_argument("sku")
    j.add_argument("krw", type=int)
    a.add_parser("stream")
    a.add_parser("withdraw")
    a.add_parser("confirm").add_argument("file", type=Path)
    args = p.parse_args()
    path, shop = args.db.absolute(), args.shop
    try:
        if args.op == "join":
            join(path, [shop, args.series, args.product, args.sku], args.krw)
            result = {"watching": True}
        elif args.op == "stream":
            while True:
                raw = sys.stdin.buffer.readline(1024)
                if not raw:
                    return
                check(raw.endswith(b"\n"))
                print(json.dumps(receive(path, shop, raw)), flush=True)
        elif args.op == "confirm":
            result = confirm(path, shop, peak.decode(peak.read(args.file)))
        else:
            peak.stop(path, shop)
            result = {"watching": False}
        print(json.dumps(result))
    except (ValueError, RecursionError, sqlite3.Error, OSError):
        p.error("Hold. Inspect consent, sequence, expiry and cart.")


if __name__ == "__main__":
    main()
