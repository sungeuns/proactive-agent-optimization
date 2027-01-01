"""One owner, twenty due watches, one public lookup. No real network or alerts."""

import json
import sqlite3
import sys
from contextlib import ExitStack, closing
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from examples.lantern.board import NOW, PAGE, RULE, SALE, guest, snapshot
from tools.lantern_board_digest import Digest
from tools.lantern_board_watch import enroll
from tools.lantern_return_group import wake_many


def exercise():
    old = Digest((replace(SALE, items=SALE.items[:1]),)).render(public=True)
    current = Digest((SALE,)).render(public=True)
    watches = tuple(replace(RULE, item=i, sku=f"TEA-{i}") for i in range(101, 120)) + (
        RULE,
    )
    with TemporaryDirectory() as tmp:
        paths = [Path(tmp) / f"{w.item}.db" for w in watches]
        for watch, path in zip(watches, paths, strict=True):
            with closing(sqlite3.connect(path)) as db:
                enroll(
                    db,
                    watch,
                    PAGE,
                    marked=True,
                    digest=True,
                    clock=lambda: NOW,
                    permitted=lambda marked, *, digest: marked and digest,
                    fetch=lambda path: snapshot(old),
                )
        reads = []
        carts = []

        def fetch(path):
            reads.append(path)
            return snapshot(current)

        def cart(watch, code):
            carts.append(watch.item)
            if watch != RULE:
                raise ValueError("Unexpected new coupon")
            return guest(code)

        with ExitStack() as stack:
            entries = tuple(
                (stack.enter_context(closing(sqlite3.connect(path))), watch)
                for path, watch in zip(paths, watches, strict=True)
            )

            def check(entries):
                return list(
                    wake_many(
                        entries,
                        PAGE,
                        clock=lambda: NOW + 1000,
                        permitted=lambda w: w in watches,
                        fetch=fetch,
                        read_cart=cart,
                    )
                )

            outcomes = check(entries)
            repeat = check(entries[-1:])
    return {
        "synthetic": True,
        "watches": len(watches),
        "returnReads": len(reads),
        "guestCarts": len(carts),
        "candidates": [info for state, info in outcomes if state == "ready"],
        "repeat": repeat[0][0],
        "externalDeliveries": 0,
    }


if __name__ == "__main__":
    print(json.dumps(exercise(), ensure_ascii=False, indent=2))
