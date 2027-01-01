"""Replay a price shortlist across independent SQLite connections and actual guest totals."""

import tempfile
from collections import Counter
from pathlib import Path

from tools import offerwatch_renew_firstgrid_split as pages

from . import catch_renew_firstgrid as trial

need = trial.need


def attempt(t, folder):
    name = "local"
    baseline = t["base"]
    live = t["sale"]
    db = folder / "private.sqlite"
    watch = {
        "store": name,
        "items": [
            {
                "id": r["id"],
                "sku": r["sku"],
                "enabled": t["kind"] != "off",
                "cap": 110000,
            }
            for r in baseline
        ],
    }
    old = t["before"] // 1000 - 1
    now = live["at"] // 1000
    pages.publish({"store": name, "asof": old, "public": baseline}, folder / "before")
    pages.publish(
        {"store": name, "asof": now, "public": live["rows"]}, folder / "after"
    )
    need(not pages.visit(folder / "before", watch, db, old)["check_cart"])
    args = (folder / "after", watch, db)
    start = pages.visit(*args, now)
    restart = pages.visit(*args, now)
    pending = pages.visit(*args, now, include_pending=True)
    need(not restart["check_cart"] and pending == start)
    d = t["decisions"]["both"]
    need([r["id"] for r in pending["check_cart"]] == d["candidates"])
    if not d["candidates"]:
        return "quiet"
    q = d["quote"]
    offer = {
        "store": name,
        "id": q["id"],
        "sku": q["sku"],
        "stock": True,
        "price": q["result"]["items"],
        "currency": "KRW",
        "quantity": 1,
        "fee": q["result"]["fee"],
        "total": q["result"]["total"],
        "at": q["end"] // 1000,
        "stop": t["stop"] // 1000,
    }
    tick = d["at"] // 1000
    try:
        result = pages.review(*args, offer, tick)
    except ValueError:
        need(t["kind"] in ("stale", "late"))
        return "hold"
    if result["action"] == "over":
        need(t["kind"] == "fee")
        return "over"
    need(
        result["action"] == "eligible"
        and result["total"] == 110000
        and t["kind"] == "sale"
    )
    need(not pages.visit(*args, tick, include_pending=True)["check_cart"])
    try:
        pages.review(*args, offer, tick)
    except ValueError:
        return "once"
    raise ValueError("Repeated acceptance")


def replay(raw):
    counts = Counter()
    for shop in raw["stores"]:
        for t in shop["trials"]:
            with tempfile.TemporaryDirectory() as temp:
                counts[attempt(t, Path(temp))] += 1
    need(counts == {"quiet": 6, "hold": 4, "over": 2, "once": 24})
    return counts
