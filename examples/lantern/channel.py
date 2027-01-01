"""A single synthetic watch. Close the local database between simulated wakes."""

import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from examples.lantern.bulletin import HTML, NOW, RULE, store_cart
from tools.lantern_channel import Page
from tools.lantern_channel_watch import enroll, wake

LINK = "https://shop.invalid/item/beam"
ITEM = {
    "id": RULE.item,
    "sku": RULE.sku,
    "type": "simple",
    "permalink": LINK,
    "short_description": HTML,
    "is_password_protected": False,
}


def guest(code):
    if code != "beam3172":
        return None
    body = store_cart(0)
    body["items"][0]["sku"] = RULE.sku
    body["coupons"][0]["code"] = code
    return body


def exercise():
    calls = []
    reads = []

    def fetch(path):
        reads.append(path)
        return Page(RULE.merchant, path, True, 1, [ITEM])

    def cart(code):
        calls.append(code)
        return guest(code)

    states = []
    with TemporaryDirectory() as folder:
        file = Path(folder) / "watch.db"
        with closing(sqlite3.connect(file)) as db:
            enroll(db, RULE, LINK, NOW - 1000)
        for delta in (0, 500):
            with closing(sqlite3.connect(file)) as db:
                states.append(
                    wake(
                        db,
                        RULE,
                        clock=lambda d=delta: NOW + d,
                        permitted=lambda: True,
                        fetch=fetch,
                        read_cart=cart,
                    )
                )
    return {
        "synthetic": True,
        "requests": reads,
        "checks": len(calls),
        "afterReopen": states,
        "externalDeliveries": 0,
    }


if __name__ == "__main__":
    if len(sys.argv) > 1:
        raise SystemExit("No external inputs")
    print(json.dumps(exercise(), indent=2))
