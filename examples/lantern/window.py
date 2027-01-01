"""Offline example of two public reads and a fresh, separately permitted cart."""

import json
import sys
from dataclasses import replace
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from examples.lantern.channel import ITEM, LINK, NOW, RULE, Page, guest
from tools.lantern_bulletin_agent import check
from tools.lantern_window_tail import POLICIES, two

WATCH = replace(RULE, item=101)


def item(i):
    if i == WATCH.item:
        return ITEM | {"id": i}
    return {
        "id": i,
        "sku": f"TEA-{i}",
        "permalink": f"https://shop.invalid/item/{i}",
        "type": "simple",
        "short_description": "",
        "is_password_protected": False,
    }


def response(url, shift):
    """Replay the old first 100, then a set of 190 that changed underfoot."""
    if url.endswith("&page=2"):
        start = 100 + shift + 1
        ids = range(start, start + 90)
    elif "&offset=" in url:
        start = int(url.split("&offset=")[1]) + shift + 1
        ids = range(start, 191 + shift)
    elif "&order=desc" in url:
        ids = range(190 + shift, 90 + shift, -1)
    else:
        ids = range(1, 101)
    return Page(WATCH.merchant, url, True, 190, [item(i) for i in ids])


def example(policy="tail", shift=1, *, permitted=True):
    reads = []
    carts = []

    def fetch(url):
        reads.append(url)
        return response(url, shift)

    def cart(code):
        carts.append(code)
        body = guest(code)
        if body:
            body["items"][0]["id"] = WATCH.item
        return body

    result = two(
        WATCH,
        LINK,
        NOW - 1000,
        policy=policy,
        clock=lambda: NOW,
        permit=lambda mode: mode == "tag" and permitted is True,
        fetch=fetch,
    )
    receipt = None
    if result.state == "found":
        receipt = check(
            WATCH,
            clock=lambda: NOW,
            permitted=lambda: permitted,
            read_notice=lambda: (WATCH.merchant, result.html),
            read_cart=cart,
        )
    return {
        "state": result.state,
        "requests": reads,
        "cartChecks": len(carts),
        "ready": receipt,
    }


if __name__ == "__main__":
    if len(sys.argv) > 1:
        raise SystemExit("No external inputs")
    print(
        json.dumps(
            {
                "synthetic": True,
                "externalDeliveries": 0,
                "shiftedOne": {k: example(k) for k in POLICIES},
                "shiftedEleven": example(shift=11),
                "revoked": example(permitted=False),
            },
            indent=2,
        )
    )
