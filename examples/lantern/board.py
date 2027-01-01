"""Two offline coupon watches, each reopening its own SQLite file.

All inputs and guest carts are synthetic. Each watch hands off one candidate
and stops reading after success. There is no notification sink.
"""

import json
import sqlite3
import sys
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from examples.lantern.cart import START, store_cart
from tools.lantern_board import Board, Page
from tools.lantern_board_digest import Digest
from tools.lantern_board_watch import enroll, wake
from tools.lantern_bulletin_agent import Subscription

NOW = START * 1000
RULE = Subscription(
    "demo-shop", 25, "BEAM-17", "KR", "", "04524", 94200, NOW - 1000, NOW + 60000
)
PAGE = Page(RULE.merchant, 42, "coupons", "https://shop.invalid/coupons/")
SALE = Board("BEAM3172", START + 12, ((10, "TEA-1"), (RULE.item, RULE.sku)), True)


def snapshot(html):
    return (
        PAGE.merchant,
        PAGE.path(),
        True,
        {
            "id": PAGE.page,
            "slug": PAGE.slug,
            "link": PAGE.link,
            "status": "publish",
            "content": {"rendered": html, "protected": False},
        },
    )


def guest(code, shipping=0):
    if code != SALE.code.lower():
        return None
    cart = store_cart(shipping)
    cart["items"][0]["sku"] = RULE.sku
    cart["coupons"][0]["code"] = code
    return RULE.merchant, True, cart


def _exercise(html, current, *, use_digest):
    reads = []
    checks = []
    after_reopen = []
    now = NOW

    def permitted(marked, *, digest=False):
        return marked is True and digest is use_digest

    def fetch(path):
        reads.append(path)
        return snapshot(html)

    def cart(code):
        checks.append(code)
        return guest(code)

    options = {
        "marked": True,
        "digest": use_digest,
        "permitted": permitted,
        "clock": lambda: now,
        "fetch": fetch,
    }
    with TemporaryDirectory() as folder:
        file = Path(folder) / "board.db"
        with closing(sqlite3.connect(file)) as db:
            enroll(db, RULE, PAGE, **options)
        html = current
        for _ in range(2):
            now += 500
            with closing(sqlite3.connect(file)) as db:
                after_reopen.append(wake(db, RULE, PAGE, read_cart=cart, **options))
    return {
        "synthetic": True,
        "publicReadsIncludingEnrollment": reads,
        "guestChecks": len(checks),
        "afterReopen": after_reopen,
        "externalDeliveries": 0,
    }


def exercise():
    return _exercise("", SALE.render(public=True), use_digest=False)


def digest_snapshots():
    """Use short synthetic lists to reproduce the count and size of the page."""
    neighbors = [(10, "TEA-1")] + [(100 + i, f"TEA-{i + 2}") for i in range(440)]
    pool = neighbors + neighbors
    background = []
    start = 0
    for i in range(150):
        # 448 product links across 150 background codes. No watched item.
        end = start + (2 if i < 2 else 3)
        products = tuple(sorted(pool[start:end]))
        background.append(Board(f"TEAS{i:04d}", START + 3600, products, True))
        start = end
    old = replace(SALE, items=SALE.items[:1])
    return Digest((*background, old)), Digest((*background, SALE))


def exercise_digest():
    before, after = digest_snapshots()
    return {
        "offers": len(after.offers),
        "linksBefore": before.validate(),
        "linksAfter": after.validate(),
        "existingCodePosition": len(before.offers),
        **_exercise(
            before.render(public=True), after.render(public=True), use_digest=True
        ),
    }


if __name__ == "__main__":
    if len(sys.argv) > 1:
        raise SystemExit("No external input")
    print(json.dumps({**exercise(), "digest": exercise_digest()}, indent=2))
