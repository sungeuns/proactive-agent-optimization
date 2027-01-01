"""Isolated WooCommerce fixture. Delays affect this caller only."""

import sys
import time
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from threading import Event

from . import catch_renew_dropgate_woo as fixture

PLAN = fixture.ROOT / "research/catch-renew-droplease-woo-plan.ko.md"
BASE = (105000, 1, 0)
EDITS = {
    "price": (110001, 1, 0),
    "fee": (105000, 1, 5001),
    "empty": (105000, 0, 0),
}
TERMS = (100, 350, 650)


def sources():
    return fixture.sources() | {
        str(p.relative_to(fixture.ROOT)): sha256(p.read_bytes()).hexdigest()
        for p in (PLAN, Path(__file__).resolve())
    }


def design(shop):
    for repeat in range(2):
        for kind in EDITS:
            for duration in TERMS:
                modes = ("direct", "guard")
                for mode in modes if (shop + repeat) % 2 else reversed(modes):
                    yield kind, duration, mode
    for kind in EDITS:
        yield kind, 900, "bypass"


def now():
    return time.time_ns() // 1_000_000


def wait_until(deadline):
    while (remaining := deadline - now()) > 0:
        time.sleep(remaining / 1000)


def save(shop, target, deadline, waiting=None):
    request = now()
    if waiting is not None:
        waiting.set()
    wait_until(deadline)
    call = now()
    edit = shop.edit(*target)
    return {"request": request, "call": call, "edit": edit, "returned": now()}


def probe(shop, deadline):
    wait_until(deadline - 50)
    return shop.quote()


def trial(shop, pool, kind, term, mode):
    start = shop.edit(*BASE)
    original = shop.quote()
    until = original["end"] + term
    result = {
        "kind": kind,
        "term": term,
        "mode": mode,
        "start": start,
        "original": original,
        "until": until,
    }
    target = EDITS[kind]
    if mode == "bypass":
        waiting = Event()
        pending = pool.submit(save, shop, target, until, waiting)
        if not waiting.wait(2):
            raise TimeoutError("missing controlled writer")
        result["side"] = save(shop, target, 0)
        result["side_cart"] = shop.quote()
        result["side_oracle"] = shop.oracle()
        result["write"] = pending.result()
    else:
        before = pool.submit(probe, shop, until)
        result["write"] = save(shop, target, until if mode == "guard" else 0)
    result["cart"] = shop.quote()
    if mode != "bypass":
        result["probe"] = before.result()
    result["oracle"] = shop.oracle()
    return result


def capture():
    data = {"sources": sources(), "runs": []}
    for n in (1, 2):
        rows = []
        with fixture.shop() as shop, ThreadPoolExecutor(1) as pool:
            for i, params in enumerate(design(n), 1):
                rows.append(trial(shop, pool, *params))
                if i % 6 == 0 or i == 39:
                    print(n, i, now(), file=sys.stderr, flush=True)
        data["runs"].append(rows)
    if data["sources"] != sources():
        raise ValueError("capture source drift")
    return data
