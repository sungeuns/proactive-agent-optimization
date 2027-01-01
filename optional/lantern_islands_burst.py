"""Deterministic capacity experiment. All pages, clocks and carts are local fakes."""

import json
import sqlite3
from contextlib import ExitStack, closing
from dataclasses import replace
from itertools import product
from pathlib import Path

from examples.lantern.board import NOW, PAGE, RULE, SALE, snapshot
from examples.lantern.cart import store_cart
from tools.lantern_board_digest import Digest
from tools.lantern_cart import need
from tools.lantern_islands import enroll
from tools.lantern_islands_index import wake_many

FILE = Path(__file__).resolve().parents[1] / "results/lantern-islands-burst.json"
SIZES = (1, 10, 20, 50, 100)
DELAYS = (100, 250, 500)
READ = 100


def trial(n, delay, width, *, paced=False):
    """One serial sweep. No retries, cart sharing, sends or external connections."""
    need(type(n) is type(width) is int and type(paced) is bool)
    sequence = delay if type(delay) is tuple else (delay,)
    need(sequence and all(type(v) is int and v > 0 for v in sequence))
    need(1 <= n <= 100 and 1 <= width <= 100)
    watches = tuple(
        replace(RULE, item=100 + i, sku=f"ITEM-{100 + i}") for i in range(n)
    )
    empty = replace(SALE, items=SALE.items[:1])
    new = replace(SALE, items=empty.items + tuple((w.item, w.sku) for w in watches))
    before = Digest((empty,)).render(public=True)
    after = Digest((new,)).render(public=True)
    now = NOW
    deadline = SALE.end * 1000
    reads = 0
    attempts = set()
    estimate = 100
    accepted = []
    last = None

    def fetch(path):
        nonlocal now, reads
        need(path == PAGE.path())
        reads += 1
        now += READ
        return snapshot(after)

    def cart(watch, code):
        nonlocal now, estimate
        need(watch not in attempts and code == SALE.code.lower())
        began_cart = now
        now += sequence[len(attempts) % len(sequence)]
        attempts.add(watch)
        estimate = now - began_cart
        data = store_cart()
        data["items"][0].update(id=watch.item, sku=watch.sku)
        data["coupons"][0]["code"] = code
        return watch.merchant, True, data

    def group(entries):
        return wake_many(
            entries,
            PAGE,
            clock=lambda: now,
            fetch=fetch,
            read_cart=cart,
            permitted=lambda w, *, marked, digest, shared, partial: (
                w in watches and marked and digest and shared and partial
            ),
        )

    with ExitStack() as stack:
        rows = []
        for w in watches:
            db = stack.enter_context(closing(sqlite3.connect(":memory:")))
            enroll(
                db,
                w,
                PAGE,
                marked=True,
                clock=lambda: NOW - 100,
                fetch=lambda _: snapshot(before),
                permitted=lambda marked, *, digest, partial: (
                    marked and digest and partial
                ),
            )
            rows.append((db, w))
        start = 0
        while start < n:
            if now + 600 > deadline:
                break
            if paced and (
                now + READ + estimate > deadline - 600 or READ + estimate > 5000
            ):
                break
            batch = tuple(rows[start : start + width])
            began = now
            cutoff = min(began + 5000, deadline - 600)
            with closing(group(batch)) as stream:
                for entry in batch:
                    if paced and now + estimate > cutoff:
                        break
                    state, value = next(stream)
                    start += 1
                    if state != "ready":
                        need(value is None and state in ("retry", "no_candidate"))
                        continue
                    watch = entry[1]
                    need(watch in attempts and now <= cutoff)
                    need(
                        value
                        == {
                            "sku": watch.sku,
                            "coupon": SALE.code,
                            "krw": 94200,
                            "until": deadline,
                        }
                    )
                    last = now - NOW
                    accepted.append(entry)
        if accepted:
            stop = (now, reads, len(attempts))
            need(list(group(tuple(accepted))) == [("spent", None)] * len(accepted))
            need(stop == (now, reads, len(attempts)))
    return {
        "size": n,
        "cartMs": list(sequence) if type(delay) is tuple else delay,
        "width": width,
        "pages": reads,
        "carts": len(attempts),
        "ready": len(accepted),
        "timedOutCarts": len(attempts) - len(accepted),
        "lastReadyMs": last,
        "elapsedMs": now - NOW,
    }


def experiment():
    rows = []
    for n, delay in product(SIZES, DELAYS):
        for method, width in (
            ("single", n),
            ("ten", 10),
            ("known", (5000 - READ) // delay),
            ("assume100", (5000 - READ) // 100),
        ):
            rows.append({"method": method, **trial(n, delay, width)})
    followup = []
    for n, delay in product(SIZES, DELAYS):
        followup.append({"method": "paced", **trial(n, delay, n, paced=True)})
    for pattern in ((100, 500), (500, 100)):
        for name, width in (
            ("single", 100),
            ("ten", 10),
            ("assume100", 49),
            ("paced", 100),
        ):
            followup.append(
                {"method": name, **trial(100, pattern, width, paced=name == "paced")}
            )
    return {
        "synthetic": True,
        "externalRequests": 0,
        "deliveries": 0,
        "pageMs": READ,
        "remainingMs": SALE.end * 1000 - NOW,
        "rows": rows,
        "followup": followup,
    }


def encoded(doc):
    return (json.dumps(doc, indent=2) + "\n").encode()


if __name__ == "__main__":
    report = experiment()
    need(FILE.read_bytes() == encoded(report))
    count = len(report["rows"]) + len(report["followup"])
    print("Verified", count, "synthetic simultaneous discount cases")
