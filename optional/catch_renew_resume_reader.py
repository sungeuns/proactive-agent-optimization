"""New local process per wake. Only the requested history reaches each reader."""

import json
import sqlite3
import sys
from contextlib import closing

from tools import offerwatch_renew_resume as feed
from tools import offerwatch_renew_resume_device as device

from . import catch_renew_wave_cases as plan


def select(db, method, body, offers):
    with closing(sqlite3.connect(db)) as c:
        state = json.loads(
            c.execute("SELECT body FROM local_watch WHERE id=1").fetchone()[0]
        )
    active = state["watches"]
    if method in feed.MODES:
        raw = body["packet"].encode()
        found = device.apply(db, "check", packet=raw, head=body["marker"].encode())[
            "items"
        ]
        return {item["sku"]: item["witness"] for item in found}
    rows = body["rows"]
    result = {}
    for k, w in active.items():
        cap = w["cap"]
        if offers[k] > cap:
            continue
        if method == "now":
            result[k] = 6
            continue
        for step, items in reversed(rows):
            if step < w["joined"]:
                break
            amount = feed.total(items[k])
            if amount is None:
                break
            if amount > cap:
                result[k] = step
                break
    return result


def main():
    db, method, fmt = sys.argv[1:]
    body = json.load(sys.stdin)
    offers = {}
    for k, text in body.pop("prices").items():
        from tools.offerwatch_renew_clock import parse_price

        unit, end = parse_price(text, fmt)
        if end != body["until"]:
            raise ValueError("offer")
        offers[k] = unit + 4000
    if set(offers) != set(plan.SKUS):
        raise ValueError("scope")
    result = select(db, method, body, offers)
    print(json.dumps([offers, result]))


if __name__ == "__main__":
    main()
