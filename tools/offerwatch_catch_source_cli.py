"""One bounded offline pilot for both sides of a dated KRW export."""

import os
import sqlite3
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from tools import offerwatch_catch_scout as scout
from tools import offerwatch_catch_source as seller
from tools import offerwatch_catch_source_cart as cart

wake = scout.wake
need = wake.need


def mirror(series, target, digest, incoming):
    """Only append an exact, externally pinned prefix extension. Never publish to a URL."""
    wake.name(series, wake.SERIES)
    wake.name(digest, r"[a-f0-9]{64}")
    need(type(incoming) is bytes and 0 < len(incoming) <= seller.MAX_FILE)
    path = Path(target).absolute()
    need(path.resolve() == path and not path.name.startswith("."))
    fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        seller.fcntl.flock(fd, seller.fcntl.LOCK_EX | seller.fcntl.LOCK_NB)
        need(not seller.existing(path.with_name("." + path.name + ".origin")))
        old = seller.existing(path)
        if seller.stamp(incoming) == digest:
            need(incoming.startswith(old))
            raw = incoming
        elif old and seller.stamp(old) == digest:
            need(
                old.endswith(incoming)
                and (len(incoming) == len(old) or old[-len(incoming) - 1] == 10)
            )
            raw = old
        else:
            need(old and len(old) + len(incoming) <= seller.MAX_FILE)
            raw = old + incoming
            need(seller.stamp(raw) == digest)
        card = wake.source.metadata(raw, series)
        need(card["end"] <= wake.millis() // 1000 and card["sha256"] == digest)
        if raw != old:
            seller.install(fd, path, old, raw)
        return {"status": "synced" if raw != old else "unchanged", **card}
    finally:
        os.close(fd)


def sample(at, fee):
    """The price of the item never changes. Shipping alone can cause a crossing."""
    stamp = datetime.fromtimestamp(at, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return (
        "id,mpn,price,sale_price,sale_price_effective_date,shipping,availability,observed_at\n"
        f"BOOK,WC-1,95000 KRW,,,KR:::{fee} KRW,in_stock,{stamp}\n"
        f"PEN,WC-2,2000 KRW,,,KR:::0 KRW,in_stock,{stamp}\n"
    ).encode("ascii")


def demo():
    """Two folders, real clocks, no external storefront and no actual notification."""
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder).resolve()
        shop, buyer = root / "shop", root / "buyer"
        shop.mkdir()
        buyer.mkdir()
        db, second = buyer / "one.db", buyer / "two.db"
        series = "Store"
        public = shop / "public.jsonl"
        copy = buyer / "local.jsonl"
        watch = {
            "series": series,
            "sku": "BOOK",
            "cap": 100000,
            "stop": wake.millis() // 1000 + 90,
        }
        for file in (db, second):
            wake.device.handle(file, ["arm", wake.millis()], watch)

        def save(fee):
            time.sleep((1030 - wake.millis() % 1000) / 1000)
            saved = wake.millis()
            return saved, seller.publish(series, public, sample(saved // 1000, fee))

        _, first = save(4000)
        mirror(series, copy, first["sha256"], public.read_bytes())
        start = wake.Snapshot(series, first["end"], copy.read_bytes())
        for file in (db, second):
            need(wake.consume(file, start)["status"] == "waiting")
        save(7000)
        wake.device.handle(second, ["withdraw"])
        saved, last = save(4000)
        delta = public.read_bytes()[first["bytes"] :]
        mirror(series, copy, last["sha256"], delta)
        events = []
        scout.listen(series, copy, 2, [db, second], direct=True, report=events.append)
        states = {e["index"]: e["status"] for e in events if "index" in e}
        info = {
            "profile": seller.PROFILE,
            "series": series,
            "saved": saved,
            "sale": saved + 15000,
            "sha256": last["sha256"],
            "consent": True,
        }
        result = wake.view("hold")
        if states.get(0) == "fetch":
            result = cart.handle("confirm", db, series, copy, info)
            if result["status"] == "checkout":
                response = info | {
                    "request": result["request"],
                    "cart": {
                        "sku": "BOOK",
                        "currency": "KRW",
                        "stock": True,
                        "quantity": 1,
                        "unit": 95000,
                        "fee": 4000,
                        "total": 99000,
                        "at": wake.millis(),
                        "end": wake.millis(),
                        "until": info["sale"],
                    },
                }
                result = cart.handle("quote", db, series, copy, response)
        return {
            "status": "demo",
            "synthetic": True,
            "observations": 3,
            "delivered_totals": [99000, 102000, 99000],
            "received_tail_bytes": len(delta),
            "permission": states.get(0, "paused"),
            "optout": states.get(1, "paused"),
            "result": result,
            "repeat": wake.device.handle(db, ["status", wake.millis()])["status"],
            "displayed": False,
        }


def run():
    try:
        args = sys.argv[1:]
        op = args[0] if args else ""
        if args == ["demo"]:
            wake.emit(demo())
        elif args == ["inspect"]:
            at, totals, _ = seller.parse(wake.device.read(seller.feed.LIMIT))
            wake.emit(
                {
                    "status": "valid",
                    "end": at,
                    "units": len(totals),
                    "future": at > wake.millis() // 1000,
                }
            )
        elif op == "feed":
            _, series, path = args
            wake.emit(seller.publish(series, path, wake.device.read(seller.feed.LIMIT)))
        elif op == "mirror":
            _, series, path, digest = args
            wake.emit(mirror(series, path, digest, wake.device.read(seller.MAX_FILE)))
        elif op in ("confirm", "quote"):
            wake.emit(cart.command(args))
        elif op in ("enroll", "scout", "local", "mcp", "withdraw"):
            scout.run()
        else:
            raise ValueError
    except (
        OSError,
        TypeError,
        ValueError,
        KeyError,
        OverflowError,
        RecursionError,
        sqlite3.Error,
        EOFError,
        TimeoutError,
    ):
        print("hold", file=sys.stderr)
        raise SystemExit(2) from None


if __name__ == "__main__":
    run()
